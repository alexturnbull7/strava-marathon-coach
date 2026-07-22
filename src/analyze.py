"""CLI: analyze recent Strava runs against the sub-3 marathon goal.

    python -m src.analyze [--days N] [--refresh]

Fetches summary runs, then per-run detail (laps + best_efforts), caching detail
under data/activities/ so repeat runs don't re-hit the API. Prints volume,
workout paces, a Riegel race prediction, and a sub-3 verdict.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date
from pathlib import Path

from . import metrics as M
from .config import ROOT
from .strava_client import StravaClient, StravaError

CACHE_DIR = ROOT / "data" / "activities"


def _load_detail(client: StravaClient, activity_id: int,
                 refresh: bool) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{activity_id}.json"
    if path.exists() and not refresh:
        try:
            return json.loads(path.read_text())
        except ValueError:
            pass  # corrupt cache -> refetch
    detail = client.get_activity(activity_id)
    path.write_text(json.dumps(detail))
    return detail


def _fetch(days: int, refresh: bool) -> list[dict]:
    after = int(time.time()) - days * 86400
    client = StravaClient()
    runs = client.get_runs(after=after)
    detailed = []
    for r in runs:
        detailed.append(_load_detail(client, int(r["id"]), refresh))
    return detailed


def _print_report(runs: list[dict]) -> None:
    # -- volume ------------------------------------------------------------
    weeks = M.weekly_volume(runs)
    print("WEEKLY VOLUME")
    for w in weeks:
        bar = "#" * int(w.miles / 3)
        print(f"  wk {w.week_start:%b %d}: {w.miles:5.1f} mi "
              f"({w.runs} runs, long {w.long_run_miles:4.1f})  {bar}")
    if weeks:
        recent = weeks[-4:]
        avg = sum(w.miles for w in recent) / len(recent)
        peak_long = max(w.long_run_miles for w in weeks)
        print(f"\n  Avg (last {len(recent)} wks): {avg:.1f} mi/wk"
              f"   Peak long run: {peak_long:.1f} mi")

    # -- workouts ----------------------------------------------------------
    print("\nWORKOUT REP PACES (rest stripped)")
    any_workout = False
    for r in sorted(runs, key=lambda r: r.get("start_date_local", "")):
        wb = M.classify_workout(r.get("laps") or [])
        if wb.is_intervals:
            any_workout = True
            date_s = (r.get("start_date_local", "") or "")[:10]
            print(f"  {date_s}  {wb.rep_count}x reps  "
                  f"{M.fmt_pace(wb.work_pace_per_mile)}  "
                  f"({wb.work_miles:.1f} mi of work)  {r.get('name','')}")
    if not any_workout:
        print("  (no clear interval sessions detected)")

    # -- prediction --------------------------------------------------------
    efforts = M.best_efforts(runs)
    preds = M.marathon_predictions(efforts)
    print("\nBEST EFFORTS  ->  RIEGEL MARATHON PROJECTION")
    for p in preds:
        e = p.from_effort
        src = f"{e.source_date:%b %d}" if e.source_date else "?"
        print(f"  {e.distance_name:>13}: {M.fmt_pace(e.pace_per_mile):>8}"
              f"  ({src})  ->  {M.fmt_duration(p.marathon_seconds)} marathon")

    # -- verdict -----------------------------------------------------------
    print("\n" + "=" * 52)
    print(f"GOAL: sub-3:00 marathon = {M.fmt_pace(M.SUB3_PACE_PER_MILE)} for 26.2")
    summary = M.summarize_prediction(preds, today=date.today())
    if not summary:
        print("Not enough best-effort data yet to project a finish time.")
        return
    proj = M.fmt_duration(summary.median_seconds)
    scope = ("recent (<=8 wks)" if summary.used_recent_only
             else "all-time — no recent efforts, may be stale")
    print(f"Projected finish (median of {summary.n_efforts} {scope} effort(s)): "
          f"{proj}")
    if summary.n_efforts > 1:
        print(f"  Range: {M.fmt_duration(summary.low_seconds)} – "
              f"{M.fmt_duration(summary.high_seconds)}")
    gap = summary.median_seconds - M.SUB3_SECONDS
    if gap <= 0:
        print(f"ON TRACK — {M.fmt_duration(-gap)} inside sub-3.")
    else:
        have = M.fmt_pace(M.pace_per_mile(M.MARATHON_M, summary.median_seconds))
        print(f"NOT YET — {M.fmt_duration(gap)} over sub-3 "
              f"(need {M.fmt_pace(M.SUB3_PACE_PER_MILE)}, projecting {have}).")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze Strava runs vs a sub-3 marathon goal.")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--refresh", action="store_true",
                        help="Ignore cached activity detail and refetch.")
    args = parser.parse_args()
    try:
        runs = _fetch(args.days, args.refresh)
    except StravaError as exc:
        print(f"Error: {exc}")
        return 1
    if not runs:
        print(f"No runs found in the last {args.days} days.")
        return 0
    _print_report(runs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
