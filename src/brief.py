"""CLI: generate the marathon coaching brief as markdown.

    python -m src.brief [--days N] [--refresh] [--stdout]

Writes reports/<date>.md (and prints the path). With --stdout, prints the brief
instead of writing. This is the artifact the scheduled loop delivers.
"""
from __future__ import annotations

import argparse
from datetime import date

from . import coach as C
from . import metrics as M
from .analyze import _fetch
from .config import ROOT
from .strava_client import StravaError

REPORTS_DIR = ROOT / "reports"


def email_subject(report: C.CoachReport) -> str:
    if report.projection_seconds is None:
        return f"Sub-3 Brief — {report.today:%b %d}: log a hard effort"
    status = "inside sub-3" if report.on_track \
        else f"{M.fmt_duration(report.gap_seconds)} over"
    return (f"Sub-3 Brief — {report.today:%b %d}: "
            f"{M.fmt_duration(report.projection_seconds)} ({status})")


def render_markdown(runs: list[dict], today: date,
                    report: C.CoachReport | None = None) -> str:
    r = report or C.build_report(runs, today)
    weeks = M.weekly_volume(runs)
    efforts = M.best_efforts(runs)
    preds = M.marathon_predictions(efforts)

    lines: list[str] = []
    lines.append(f"# Sub-3 Marathon Brief — {today:%b %d, %Y}")
    lines.append("")
    lines.append(f"**{r.summary}**")
    lines.append("")
    lines.append(f"- **Goal:** sub-3:00 at {C.RACE_NAME} "
                 f"({C.RACE_DATE:%b %d}) — {M.fmt_pace(M.SUB3_PACE_PER_MILE)} for 26.2")
    lines.append(f"- **Phase:** {r.phase} ({r.weeks_to_race} weeks out)")
    if r.projection_seconds is not None:
        status = "inside sub-3" if r.on_track else \
            f"{M.fmt_duration(r.gap_seconds)} over"
        lines.append(f"- **Projected finish:** {M.fmt_duration(r.projection_seconds)}"
                     f" ({status})")
    lines.append(f"- **Recent volume:** {r.avg_mpw:.0f} mi/wk (4-wk avg) · "
                 f"peak long run {r.peak_long_run:.0f} mi")
    lines.append("")

    lines.append("## Priorities")
    for i, rec in enumerate(r.recommendations, 1):
        lines.append(f"{i}. {rec}")
    lines.append("")

    lines.append("## Race predictions (Riegel)")
    if preds:
        lines.append("| Effort | Pace | When | → Marathon |")
        lines.append("|---|---|---|---|")
        for p in preds:
            e = p.from_effort
            when = f"{e.source_date:%b %d}" if e.source_date else "?"
            lines.append(f"| {e.distance_name} | {M.fmt_pace(e.pace_per_mile)} | "
                         f"{when} | {M.fmt_duration(p.marathon_seconds)} |")
    else:
        lines.append("_No qualifying best-effort data yet._")
    lines.append("")

    lines.append("## Weekly volume")
    lines.append("| Week | Miles | Runs | Long |")
    lines.append("|---|---|---|---|")
    for w in weeks[-8:]:
        lines.append(f"| {w.week_start:%b %d} | {w.miles:.1f} | {w.runs} | "
                     f"{w.long_run_miles:.1f} |")
    lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate the coaching brief.")
    parser.add_argument("--days", type=int, default=120)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--stdout", action="store_true",
                        help="Print the brief instead of writing a file.")
    parser.add_argument("--email", action="store_true",
                        help="Email the brief via SMTP (config in .env).")
    args = parser.parse_args()

    today = date.today()
    try:
        runs = _fetch(args.days, args.refresh)
    except StravaError as exc:
        print(f"Error: {exc}")
        return 1
    if not runs:
        print(f"No runs found in the last {args.days} days.")
        return 0

    report = C.build_report(runs, today)
    md = render_markdown(runs, today, report)

    if args.stdout:
        print(md)
        return 0

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / f"{today:%Y-%m-%d}.md"
    # Explicit utf-8: the brief contains em-dashes/arrows, and launchd runs with
    # an ASCII locale where the default encoding would raise UnicodeEncodeError.
    path.write_text(md, encoding="utf-8")
    path.chmod(0o600)   # personal training data
    print(f"Wrote {path}")

    if args.email:
        # Import here so the SMTP path is only required when emailing.
        from .notify import send_email
        try:
            to = send_email(email_subject(report), md)
            print(f"Emailed brief to {to}")
        except Exception as exc:  # noqa: BLE001 — surface any delivery failure
            print(f"Email failed: {exc}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
