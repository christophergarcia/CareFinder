#!/usr/bin/env python3
"""Check Care Finder's bundled directory against live CHHS Open Data datasets.

Reports:
  - Missing or closed tracked facilities in CHHS (DHCS SUD & CDPH)
  - Address or phone changes compared to the last reviewed CHHS baseline
  - Expired licenses/certifications (and upcoming expirations within 30 days)
  - Optional HTTP reachability checks on manual provider pages (--check-urls)

Exit codes:
  0  No drift detected (or --fail-on-drift not set)
  1  Drift detected (when --fail-on-drift is passed)
  2  Upstream fetch/config error
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED_PATH = ROOT / "Resources" / "kern_facilities_seed.json"
SOURCES_PATH = ROOT / "Scripts" / "directory_sources.json"
CHHS_BASE = "https://data.chhs.ca.gov/api/3/action/datastore_search"
USER_AGENT = "CareFinder-DirectoryDrift/1.0 (+https://cmgarcia.com/carefinder/)"


def normalize(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).upper()


def fetch_chhs_records(resource_id: str, county_filter: dict[str, str]) -> list[dict]:
    records: list[dict] = []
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
        req = urllib.request.Request(f"{CHHS_BASE}?{params}", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if not payload.get("success") or "result" not in payload:
            raise RuntimeError(f"CHHS returned unsuccessful payload for {resource_id}")
        page = payload["result"]
        batch = page.get("records", [])
        records.extend(batch)
        offset += len(batch)
        if not batch or offset >= page.get("total", 0) or offset >= 50_000:
            break
    return records


def parse_expiration(raw: str | None) -> dt.date | None:
    if not raw:
        return None
    text = str(raw).strip()
    if "T" in text:
        try:
            return dt.date.fromisoformat(text.split("T", 1)[0])
        except ValueError:
            pass
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def check_url(url: str) -> tuple[int | None, str | None]:
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, None
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405):
                continue
            return exc.code, f"HTTP {exc.code}"
        except Exception as exc:
            return None, str(exc)
    return None, "Request failed"


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Care Finder directory for upstream CHHS drift.")
    parser.add_argument("--seed", type=Path, default=SEED_PATH)
    parser.add_argument("--sources", type=Path, default=SOURCES_PATH)
    parser.add_argument("--check-urls", action="store_true", help="Also verify watched provider URLs respond")
    parser.add_argument("--fail-on-drift", action="store_true", help="Exit 1 when drift findings are present")
    parser.add_argument("--report", type=Path, help="Write Markdown report to this file")
    args = parser.parse_args()

    seed_records = json.loads(args.seed.read_text(encoding="utf-8"))
    seed_by_id = {r["id"]: r for r in seed_records}
    sources = json.loads(args.sources.read_text(encoding="utf-8"))

    tracked = sources["trackedFacilities"]
    manual_only = set(sources.get("manualOnlyFacilities", []))
    known_ids = set(tracked.keys()) | manual_only

    drift: list[str] = []
    warnings: list[str] = []
    today = dt.datetime.now(dt.timezone.utc).date()

    # Verify manifest stays in sync with seed IDs.
    untracked_seed = sorted(set(seed_by_id.keys()) - known_ids)
    stale_manifest = sorted(known_ids - set(seed_by_id.keys()))
    if untracked_seed:
        drift.append(f"Seed IDs missing from `Scripts/directory_sources.json`: {', '.join(untracked_seed)}")
    if stale_manifest:
        drift.append(f"Manifest IDs no longer in `Resources/kern_facilities_seed.json`: {', '.join(stale_manifest)}")

    # Fetch each configured CHHS dataset once.
    datasets: dict[str, dict[str, dict]] = {}
    dataset_meta = sources["chhsDatasets"]
    for key, cfg in dataset_meta.items():
        try:
            rows = fetch_chhs_records(cfg["resourceId"], cfg["countyFilter"])
        except Exception as exc:
            print(f"ERROR: Failed to query CHHS dataset '{key}': {exc}", file=sys.stderr)
            return 2
        id_field = cfg["idField"]
        datasets[key] = {str(row.get(id_field, "")).strip(): row for row in rows if row.get(id_field) is not None}

    # Check every CHHS-tracked facility.
    for seed_id, spec in tracked.items():
        if seed_id not in seed_by_id:
            continue
        ds_key = spec["dataset"]
        cfg = dataset_meta[ds_key]
        record_id = str(spec["recordId"])
        row = datasets[ds_key].get(record_id)
        name = seed_by_id[seed_id]["name"]

        if row is None:
            drift.append(
                f"**`{seed_id}` ({name})**: Record `{record_id}` is no longer present in {cfg['name']}."
            )
            continue

        status_field = cfg.get("statusField")
        if status_field:
            status = normalize(str(row.get(status_field, "")))
            if status and status != "OPEN":
                drift.append(f"**`{seed_id}` ({name})**: CHHS status changed to `{status}` (expected `OPEN`).")

        live_addr = normalize(str(row.get(cfg["addressField"], "")))
        base_addr = normalize(spec.get("baselineAddress"))
        if base_addr and live_addr != base_addr:
            drift.append(
                f"**`{seed_id}` ({name})**: CHHS address changed from `{spec['baselineAddress']}` to `{row.get(cfg['addressField'])}`."
            )

        live_phone = normalize(str(row.get(cfg["phoneField"], "")))
        base_phone = normalize(spec.get("baselinePhone"))
        if base_phone and live_phone != base_phone:
            drift.append(
                f"**`{seed_id}` ({name})**: CHHS phone changed from `{spec['baselinePhone']}` to `{row.get(cfg['phoneField'])}`."
            )

        exp_raw = row.get(cfg.get("expirationField", ""))
        exp_date = parse_expiration(exp_raw)
        if exp_date is not None:
            days_left = (exp_date - today).days
            if days_left < 0:
                drift.append(
                    f"**`{seed_id}` ({name})**: CHHS license/certification `{record_id}` expired on `{exp_date.isoformat()}`."
                )
            elif days_left <= 30:
                warnings.append(
                    f"**`{seed_id}` ({name})**: CHHS license/certification `{record_id}` expires soon (`{exp_date.isoformat()}`, {days_left}d)."
                )

    url_issues: list[str] = []
    if args.check_urls:
        for entry in sources.get("watchedUrls", []):
            code, err = check_url(entry["url"])
            if err or (code is not None and code >= 400):
                url_issues.append(f"**{entry['name']}** ({entry['url']}): {err or f'HTTP {code}'}")

    lines = [
        f"# Care Finder Directory Drift Check ({today.isoformat()})",
        "",
        f"- Checked **{len(tracked)}** CHHS-tracked facilities across **{len(datasets)}** datasets "
        f"({', '.join(f'{k}: {len(v)} Kern rows' for k, v in datasets.items())}).",
        f"- **{len(manual_only)}** county/outpatient mental health listings require periodic manual verification.",
        "",
    ]

    if drift:
        lines.append("## Drift detected (review required)")
        lines.extend(f"- {item}" for item in drift)
        lines.append("")
    else:
        lines.append("## Status")
        lines.append("- No CHHS address, phone, status, or expiration drift detected.")
        lines.append("")

    if warnings:
        lines.append("## Upcoming license/certification renewals")
        lines.extend(f"- {item}" for item in warnings)
        lines.append("")

    if url_issues:
        lines.append("## Provider URL warnings")
        lines.extend(f"- {item}" for item in url_issues)
        lines.append("")

    lines.append("## Next steps if updating listings")
    lines.append("1. Verify changes directly with the provider or KernBHRS.")
    lines.append("2. Update `Resources/kern_facilities_seed.json` (advance `lastUpdated`) and `Scripts/directory_sources.json`.")
    lines.append("3. Run `python3 Scripts/build_directory_feed.py`, `Scripts/check-core.sh --fuzz`, and `swift Scripts/VerifyAddresses.swift`.")
    lines.append("4. Publish the updated `Website/directory/v1.json` to `cmgarcia.com/carefinder/directory/v1.json`.")
    lines.append("")

    report = "\n".join(lines)
    print(report)
    if args.report:
        args.report.write_text(report, encoding="utf-8")

    if args.fail_on_drift and drift:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
