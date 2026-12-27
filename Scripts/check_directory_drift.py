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

Optional OpenObserve logging (--openobserve):
  Posts structured JSON events to a local OpenObserve stream (default:
  http://127.0.0.1:5080/api/default/carefinder_drift/_json) using OO_USER and
  OO_TOKEN (ingestion-only credentials from /srv/openobserve/collector.env).

Exit codes:
  0  No drift detected (or --fail-on-drift not set)
  1  Drift detected (when --fail-on-drift is passed)
  2  Upstream fetch/config/ingest error
"""

import argparse
import base64
import datetime as dt
import io
import json
import os
import re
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


def send_to_openobserve(events):
    base_url = os.environ.get("OO_URL", "http://127.0.0.1:5080").rstrip("/")
    org = os.environ.get("OO_ORG", "default").strip()
    stream = os.environ.get("OO_STREAM", "carefinder_drift").strip()
    user = os.environ.get("OO_USER", "").strip()
    token = os.environ.get("OO_TOKEN", "").strip()

    if not user or not token:
        raise RuntimeError("OO_USER and OO_TOKEN must be set for OpenObserve ingestion")
    if not re.match(r"^[A-Za-z0-9_-]+$", org) or not re.match(r"^[A-Za-z0-9_-]+$", stream):
        raise RuntimeError("Invalid OpenObserve org or stream name")

    url = "{}/api/{}/{}/_json".format(base_url, org, stream)
    creds = base64.b64encode("{}:{}".format(user, token).encode("utf-8")).decode("ascii")
    body = json.dumps(events).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": "Basic {}".format(creds),
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status < 200 or resp.status >= 300:
            raise RuntimeError("OpenObserve returned HTTP {}".format(resp.status))
        return json.loads(resp.read().decode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description="Check Care Finder directory for upstream CHHS drift.")
    parser.add_argument("--seed", default=DEFAULT_SEED, help="Path to seed JSON or live v1.json feed")
    parser.add_argument("--sources", default=DEFAULT_SOURCES, help="Path to directory_sources.json")
    parser.add_argument("--check-urls", action="store_true", help="Also verify watched provider URLs respond")
    parser.add_argument("--fail-on-drift", action="store_true", help="Exit 1 when drift findings are present")
    parser.add_argument("--report", help="Write report text to this file")
    parser.add_argument("--openobserve", action="store_true", help="Ingest structured results into OpenObserve")
    args = parser.parse_args()

    now_utc = dt.datetime.now(dt.timezone.utc)
    today = now_utc.date()
    run_id = now_utc.strftime("%Y%m%dT%H%M%SZ")

    seed_records = load_facilities(args.seed)
    seed_by_id = {r["id"]: r for r in seed_records}
    sources = load_json(args.sources)

    tracked = sources["trackedFacilities"]
    manual_only = set(sources.get("manualOnlyFacilities", []))
    known_ids = set(tracked.keys()) | manual_only

    drift = []
    warnings = []
    fetch_errors = []
    oo_events = []

    def add_event(event_type, detail, facility_id="", facility_name="", dataset="", record_id="", field=""):
        oo_events.append(
            {
                "app": "carefinder",
                "run_id": run_id,
                "check_date": today.isoformat(),
                "event_type": event_type,
                "facility_id": facility_id,
                "facility_name": facility_name,
                "dataset": dataset,
                "record_id": record_id,
                "field": field,
                "detail": detail,
            }
        )

    untracked_seed = sorted(set(seed_by_id.keys()) - known_ids)
    stale_manifest = sorted(known_ids - set(seed_by_id.keys()))
    if untracked_seed:
        msg = "Seed IDs missing from directory_sources.json: {}".format(", ".join(untracked_seed))
        drift.append(msg)
        add_event("drift", msg, field="manifest")
    if stale_manifest:
        msg = "Manifest IDs no longer in directory: {}".format(", ".join(stale_manifest))
        drift.append(msg)
        add_event("drift", msg, field="manifest")

    datasets = {}
    dataset_meta = sources["chhsDatasets"]
    for key, cfg in sorted(dataset_meta.items()):
        try:
            rows = fetch_chhs_records(cfg["resourceId"], cfg["countyFilter"])
        except Exception as exc:
            msg = "Failed to query CHHS dataset '{}': {}".format(key, exc)
            fetch_errors.append(msg)
            add_event("fetch_error", msg, dataset=key)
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
            msg = "{} ({}): Record {} is no longer present in {}.".format(
                seed_id, name, record_id, cfg["name"]
            )
            drift.append(msg)
            add_event("drift", msg, seed_id, name, ds_key, record_id, "missing")
            continue

        status_field = cfg.get("statusField")
        if status_field:
            status = normalize(str(row.get(status_field, "")))
            if status and status != "OPEN":
                msg = "{} ({}): CHHS status changed to {} (expected OPEN).".format(
                    seed_id, name, status
                )
                drift.append(msg)
                add_event("drift", msg, seed_id, name, ds_key, record_id, "status")

        live_addr = normalize(str(row.get(cfg["addressField"], "")))
        base_addr = normalize(spec.get("baselineAddress"))
        if base_addr and live_addr != base_addr:
            msg = "{} ({}): CHHS address changed from '{}' to '{}'.".format(
                seed_id, name, spec["baselineAddress"], row.get(cfg["addressField"])
            )
            drift.append(msg)
            add_event("drift", msg, seed_id, name, ds_key, record_id, "address")

        live_phone = normalize(str(row.get(cfg["phoneField"], "")))
        base_phone = normalize(spec.get("baselinePhone"))
        if base_phone and live_phone != base_phone:
            msg = "{} ({}): CHHS phone changed from '{}' to '{}'.".format(
                seed_id, name, spec["baselinePhone"], row.get(cfg["phoneField"])
            )
            drift.append(msg)
            add_event("drift", msg, seed_id, name, ds_key, record_id, "phone")

        exp_raw = row.get(cfg.get("expirationField", ""))
        exp_date = parse_expiration(exp_raw)
        if exp_date is not None:
            days_left = (exp_date - today).days
            if days_left < 0:
                msg = "{} ({}): CHHS license/certification {} expired on {}.".format(
                    seed_id, name, record_id, exp_date.isoformat()
                )
                drift.append(msg)
                add_event("drift", msg, seed_id, name, ds_key, record_id, "expiration")
            elif days_left <= 30:
                msg = "{} ({}): CHHS license/certification {} expires soon ({}, {}d).".format(
                    seed_id, name, record_id, exp_date.isoformat(), days_left
                )
                warnings.append(msg)
                add_event("renewal_warning", msg, seed_id, name, ds_key, record_id, "expiration")

    url_issues = []
    if args.check_urls:
        for entry in sources.get("watchedUrls", []):
            code, err = check_url(entry["url"])
            if err or (code is not None and code >= 400):
                msg = "{} ({}): {}".format(entry["name"], entry["url"], err or "HTTP {}".format(code))
                url_issues.append(msg)
                add_event("url_warning", msg, facility_name=entry["name"], field="url")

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

    if args.openobserve:
        run_status = "error" if fetch_errors else ("drift" if drift else "ok")
        summary_event = {
            "app": "carefinder",
            "run_id": run_id,
            "check_date": today.isoformat(),
            "event_type": "run_summary",
            "status": run_status,
            "drift_count": len(drift),
            "warning_count": len(warnings),
            "url_warning_count": len(url_issues),
            "fetch_error_count": len(fetch_errors),
            "tracked_count": len(tracked),
            "manual_count": len(manual_only),
            "datasets": ds_summary,
            "detail": report,
        }
        try:
            res = send_to_openobserve([summary_event] + oo_events)
            print("Logged {} event(s) to OpenObserve ({}).".format(1 + len(oo_events), res.get("code", "ok")))
        except Exception as exc:
            sys.stderr.write("ERROR: Failed to ingest drift events into OpenObserve: {}\n".format(exc))
            return 2

    if fetch_errors:
        return 2
    if args.fail_on_drift and drift:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
