#!/usr/bin/env python3
"""Build or verify Website/directory/v1.json from Resources/kern_facilities_seed.json.

Usage:
    python3 Scripts/build_directory_feed.py          # write Website/directory/v1.json
    python3 Scripts/build_directory_feed.py --check  # exit non-zero if out of sync
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED_PATH = ROOT / "Resources" / "kern_facilities_seed.json"
FEED_PATH = ROOT / "Website" / "directory" / "v1.json"
SCHEMA_VERSION = 1


def parse_iso8601_utc(value: str) -> dt.datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"Expected ISO-8601 timestamp string, got {value!r}")
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = dt.datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError(f"Timestamp missing timezone: {value!r}")
    return parsed.astimezone(dt.timezone.utc)


def build_feed(seed_path: Path) -> str:
    records = json.loads(seed_path.read_text(encoding="utf-8"))
    if not isinstance(records, list) or not records:
        raise ValueError(f"{seed_path} must contain a non-empty JSON array")

    ids = [r.get("id") for r in records]
    if any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("Facility IDs must be non-empty and unique")

    reviewed_at = max(parse_iso8601_utc(r["lastUpdated"]) for r in records)
    envelope = {
        "schemaVersion": SCHEMA_VERSION,
        "reviewedAt": reviewed_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "facilities": records,
    }
    return json.dumps(envelope, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or check Care Finder static directory feed.")
    parser.add_argument("--seed", type=Path, default=SEED_PATH, help="Input seed JSON path")
    parser.add_argument("--output", type=Path, default=FEED_PATH, help="Output feed JSON path")
    parser.add_argument("--check", action="store_true", help="Verify output matches seed without writing")
    args = parser.parse_args()

    rendered = build_feed(args.seed)

    if args.check:
        if not args.output.exists():
            print(f"ERROR: {args.output} does not exist. Run Scripts/build_directory_feed.py.", file=sys.stderr)
            return 1
        existing = args.output.read_text(encoding="utf-8")
        if existing != rendered:
            print(
                f"ERROR: {args.output} is out of sync with {args.seed}. "
                "Run `python3 Scripts/build_directory_feed.py`.",
                file=sys.stderr,
            )
            return 1
        print(f"OK: {args.output.relative_to(ROOT)} matches {args.seed.relative_to(ROOT)}")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    print(f"Wrote {args.output.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
