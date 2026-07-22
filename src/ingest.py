"""CLI: fetch recent runs from Strava and print a quick summary.

    python -m src.ingest [--days N]

This is the ingest slice's smoke test against the live API. Analysis and
coaching are separate slices built on top of get_runs().
"""
from __future__ import annotations

import argparse
import time

from .strava_client import StravaClient, StravaError

METERS_PER_MILE = 1609.344


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch recent Strava runs.")
    parser.add_argument("--days", type=int, default=30,
                        help="How many days back to fetch (default: 30).")
    args = parser.parse_args()

    after = int(time.time()) - args.days * 86400
    client = StravaClient()
    try:
        runs = client.get_runs(after=after)
    except StravaError as exc:
        print(f"Error: {exc}")
        return 1

    if not runs:
        print(f"No runs found in the last {args.days} days.")
        return 0

    total_miles = sum(r.get("distance", 0) for r in runs) / METERS_PER_MILE
    print(f"{len(runs)} runs in the last {args.days} days — "
          f"{total_miles:.1f} total miles\n")
    for r in sorted(runs, key=lambda r: r.get("start_date_local", "")):
        miles = r.get("distance", 0) / METERS_PER_MILE
        moving_s = r.get("moving_time", 0)
        pace = ""
        if miles > 0 and moving_s > 0:
            sec_per_mile = moving_s / miles
            pace = f"{int(sec_per_mile // 60)}:{int(sec_per_mile % 60):02d}/mi"
        date = (r.get("start_date_local", "") or "")[:10]
        print(f"  {date}  {miles:5.1f} mi  {pace:>9}  {r.get('name', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
