#!/usr/bin/env python3
"""Check Care Finder's directory against live CHHS Open Data datasets.

Compatible with Python 3.5+ (runs both locally on macOS and on Debian 9 Linode)
using only the Python standard library.

Accepts either Resources/kern_facilities_seed.json (JSON array) or the live
hosted feed Website/directory/v1.json (envelope with "facilities").

Reports:
  - Missing or closed tracked facilities in CHHS (DHCS SUD & CDPH)
  - Address or phone changes compared to the last reviewed CHHS baseline
  - Expired licenses/certifications (and upcoming expirations within 30 days)
  - Optional HTTP reachability checks on manual provider pages (--check-urls)

Optional SMTP email notifications (--email):
  Reads SMTP_HOST (default smtp.mail.me.com), SMTP_PORT (default 587),
  SMTP_USER, SMTP_PASS, MAIL_FROM, MAIL_TO from environment variables.
  By default, sends email only when drift or an upstream fetch error occurs.
  Pass --email-always to send even when no drift is detected, or --test-email
  to verify SMTP delivery immediately.

Exit codes:
  0  No drift detected (or --fail-on-drift not set)
  1  Drift detected (when --fail-on-drift is passed)
  2  Upstream fetch/config/email error
"""

import argparse
import datetime as dt
from email.mime.text import MIMEText
from email.utils import formatdate, parseaddr
import io
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SEED = os.path.join(ROOT, "Resources", "kern_facilities_seed.json")
DEFAULT_SOURCES = os.path.join(ROOT, "Scripts", "directory_sources.json")
CHHS_BASE = "https://data.chhs.ca.gov/api/3/action/datastore_search"
USER_AGENT = "CareFinder-DirectoryDrift/1.0 (+https://cmgarcia.com/carefinder/)"


def normalize(text):
    return re.sub(r"\s+", " ", (text or "").strip()).upper()


def load_json(path):
    with io.open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def load_facilities(path):
    data = load_json(path)
    if isinstance(data, dict) and isinstance(data.get("facilities"), list):
        return data["facilities"]
    if isinstance(data, list):
        return data
    raise ValueError("Unsupported directory JSON format in {}".format(path))


def fetch_chhs_records(resource_id, county_filter):
    records = []
    offset = 0
    limit = 500
    while True:
        params = urllib.parse.urlencode(
            {
                "resource_id": resource_id,
                "filters": json.dumps(county_filter),
                "limit": limit,
                "offset": offset,
            }
        )
        req = urllib.request.Request(
            "{}?{}".format(CHHS_BASE, params),
            headers={"User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if not payload.get("success") or "result" not in payload:
            raise RuntimeError("CHHS returned unsuccessful payload for {}".format(resource_id))
        page = payload["result"]
        batch = page.get("records", [])
        records.extend(batch)
        offset += len(batch)
        if not batch or offset >= page.get("total", 0) or offset >= 50000:
            break
    return records


def parse_expiration(raw):
    if not raw:
        return None
    text = str(raw).strip()
    if "T" in text:
        text = text.split("T", 1)[0]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def check_url(url):
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, None
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405):
                continue
            return exc.code, "HTTP {}".format(exc.code)
        except Exception as exc:
            return None, str(exc)
    return None, "Request failed"


def send_email(subject, body):
    host = os.environ.get("SMTP_HOST", "smtp.mail.me.com").strip()
    port = int(os.environ.get("SMTP_PORT", "587").strip())
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    mail_from = os.environ.get("MAIL_FROM", "").strip()
    mail_to = os.environ.get("MAIL_TO", "").strip()

    missing = [
        name
        for name, value in (
            ("SMTP_HOST", host),
            ("SMTP_USER", user),
            ("SMTP_PASS", password),
            ("MAIL_FROM", mail_from),
            ("MAIL_TO", mail_to),
        )
        if not value or value.startswith("REPLACE_")
    ]
    if missing:
        raise RuntimeError(
            "Email notifications requested but environment variables are not configured: {}".format(
                ", ".join(missing)
            )
        )

    envelope_from = parseaddr(mail_from)[1] or mail_from
    recipients = [parseaddr(addr.strip())[1] or addr.strip() for addr in mail_to.split(",") if addr.strip()]
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = ", ".join(addr.strip() for addr in mail_to.split(",") if addr.strip())
    msg["Date"] = formatdate(localtime=True)

    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
    try:
        server.ehlo()
        if port != 465:
            server.starttls(context=context)
            server.ehlo()
        server.login(user, password)
        server.sendmail(envelope_from, recipients, msg.as_string())
    finally:
        try:
            server.quit()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description="Check Care Finder directory for upstream CHHS drift.")
    parser.add_argument("--seed", default=DEFAULT_SEED, help="Path to seed JSON or live v1.json feed")
    parser.add_argument("--sources", default=DEFAULT_SOURCES, help="Path to directory_sources.json")
    parser.add_argument("--check-urls", action="store_true", help="Also verify watched provider URLs respond")
    parser.add_argument("--fail-on-drift", action="store_true", help="Exit 1 when drift findings are present")
    parser.add_argument("--report", help="Write Markdown report to this file")
    parser.add_argument("--email", action="store_true", help="Send email via SMTP when drift or fetch errors occur")
    parser.add_argument("--email-always", action="store_true", help="Send email via SMTP even when no drift is found")
    parser.add_argument("--test-email", action="store_true", help="Send a test notification email and exit")
    args = parser.parse_args()

    today = dt.datetime.utcnow().date()

    if args.test_email:
        subject = "[Care Finder] Drift monitor email test ({})".format(today.isoformat())
        body = (
            "This is a test notification from the Care Finder directory drift monitor "
            "running on cmgarcia.com.\n\n"
            "If you received this message, weekly CHHS drift alerts are configured and working.\n"
        )
        try:
            send_email(subject, body)
        except Exception as exc:
            sys.stderr.write("ERROR: Test email failed: {}\n".format(exc))
            return 2
        print("Sent test email successfully.")
        return 0

    seed_records = load_facilities(args.seed)
    seed_by_id = {r["id"]: r for r in seed_records}
    sources = load_json(args.sources)

    tracked = sources["trackedFacilities"]
    manual_only = set(sources.get("manualOnlyFacilities", []))
    known_ids = set(tracked.keys()) | manual_only

    drift = []
    warnings = []
    fetch_errors = []

    untracked_seed = sorted(set(seed_by_id.keys()) - known_ids)
    stale_manifest = sorted(known_ids - set(seed_by_id.keys()))
    if untracked_seed:
        drift.append(
            "Seed IDs missing from directory_sources.json: {}".format(", ".join(untracked_seed))
        )
    if stale_manifest:
        drift.append(
            "Manifest IDs no longer in directory: {}".format(", ".join(stale_manifest))
        )

    datasets = {}
    dataset_meta = sources["chhsDatasets"]
    for key, cfg in dataset_meta.items():
        try:
            rows = fetch_chhs_records(cfg["resourceId"], cfg["countyFilter"])
        except Exception as exc:
            fetch_errors.append("Failed to query CHHS dataset '{}': {}".format(key, exc))
            continue
        id_field = cfg["idField"]
        datasets[key] = {
            str(row.get(id_field, "")).strip(): row
            for row in rows
            if row.get(id_field) is not None
        }

    for seed_id, spec in sorted(tracked.items()):
        if seed_id not in seed_by_id:
            continue
        ds_key = spec["dataset"]
        if ds_key not in datasets:
            continue
        cfg = dataset_meta[ds_key]
        record_id = str(spec["recordId"])
        row = datasets[ds_key].get(record_id)
        name = seed_by_id[seed_id]["name"]

        if row is None:
            drift.append(
                "{} ({}): Record {} is no longer present in {}.".format(
                    seed_id, name, record_id, cfg["name"]
                )
            )
            continue

        status_field = cfg.get("statusField")
        if status_field:
            status = normalize(str(row.get(status_field, "")))
            if status and status != "OPEN":
                drift.append(
                    "{} ({}): CHHS status changed to {} (expected OPEN).".format(
                        seed_id, name, status
                    )
                )

        live_addr = normalize(str(row.get(cfg["addressField"], "")))
        base_addr = normalize(spec.get("baselineAddress"))
        if base_addr and live_addr != base_addr:
            drift.append(
                "{} ({}): CHHS address changed from '{}' to '{}'.".format(
                    seed_id, name, spec["baselineAddress"], row.get(cfg["addressField"])
                )
            )

        live_phone = normalize(str(row.get(cfg["phoneField"], "")))
        base_phone = normalize(spec.get("baselinePhone"))
        if base_phone and live_phone != base_phone:
            drift.append(
                "{} ({}): CHHS phone changed from '{}' to '{}'.".format(
                    seed_id, name, spec["baselinePhone"], row.get(cfg["phoneField"])
                )
            )

        exp_raw = row.get(cfg.get("expirationField", ""))
        exp_date = parse_expiration(exp_raw)
        if exp_date is not None:
            days_left = (exp_date - today).days
            if days_left < 0:
                drift.append(
                    "{} ({}): CHHS license/certification {} expired on {}.".format(
                        seed_id, name, record_id, exp_date.isoformat()
                    )
                )
            elif days_left <= 30:
                warnings.append(
                    "{} ({}): CHHS license/certification {} expires soon ({}, {}d).".format(
                        seed_id, name, record_id, exp_date.isoformat(), days_left
                    )
                )

    url_issues = []
    if args.check_urls:
        for entry in sources.get("watchedUrls", []):
            code, err = check_url(entry["url"])
            if err or (code is not None and code >= 400):
                url_issues.append(
                    "{} ({}): {}".format(entry["name"], entry["url"], err or "HTTP {}".format(code))
                )

    ds_summary = ", ".join(
        "{}: {} Kern rows".format(k, len(v)) for k, v in sorted(datasets.items())
    )
    lines = [
        "Care Finder Directory Drift Check ({})".format(today.isoformat()),
        "",
        "- Checked {} CHHS-tracked facilities across {} datasets ({}).".format(
            len(tracked), len(datasets), ds_summary or "none fetched"
        ),
        "- {} county/outpatient mental health listings require periodic manual verification.".format(
            len(manual_only)
        ),
        "",
    ]

    if fetch_errors:
        lines.append("Upstream fetch errors")
        for item in fetch_errors:
            lines.append("- {}".format(item))
        lines.append("")

    if drift:
        lines.append("Drift detected (review required)")
        for item in drift:
            lines.append("- {}".format(item))
        lines.append("")
    elif not fetch_errors:
        lines.append("Status")
        lines.append("- No CHHS address, phone, status, or expiration drift detected.")
        lines.append("")

    if warnings:
        lines.append("Upcoming license/certification renewals")
        for item in warnings:
            lines.append("- {}".format(item))
        lines.append("")

    if url_issues:
        lines.append("Provider URL warnings")
        for item in url_issues:
            lines.append("- {}".format(item))
        lines.append("")

    lines.append("Next steps if updating listings")
    lines.append("1. Verify changes directly with the provider or KernBHRS.")
    lines.append("2. Update Resources/kern_facilities_seed.json (advance lastUpdated) and Scripts/directory_sources.json.")
    lines.append("3. Run python3 Scripts/build_directory_feed.py, Scripts/check-core.sh --fuzz, and swift Scripts/VerifyAddresses.swift.")
    lines.append("4. Publish the updated Website/directory/v1.json to cmgarcia.com/carefinder/directory/v1.json.")
    lines.append("")

    report = "\n".join(lines)
    print(report)
    if args.report:
        with io.open(args.report, "w", encoding="utf-8") as handle:
            handle.write(report)

    should_email = args.email_always or (args.email and (bool(drift) or bool(fetch_errors)))
    if should_email:
        if fetch_errors:
            subject = "[Care Finder] CHHS drift check error ({})".format(today.isoformat())
        elif drift:
            subject = "[Care Finder] Directory drift detected ({} item{})".format(
                len(drift), "" if len(drift) == 1 else "s"
            )
        else:
            subject = "[Care Finder] Directory drift check OK ({})".format(today.isoformat())
        try:
            send_email(subject, report)
            print("Notification email sent.")
        except Exception as exc:
            sys.stderr.write("ERROR: Failed to send notification email: {}\n".format(exc))
            return 2

    if fetch_errors:
        return 2
    if args.fail_on_drift and drift:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
