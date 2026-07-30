"""CLI: generate the marathon coaching brief as markdown.

    python -m src.brief [--days N] [--refresh] [--stdout]

Writes reports/<date>.md (and prints the path). With --stdout, prints the brief
instead of writing. This is the artifact the scheduled loop delivers.
"""
from __future__ import annotations

import argparse
import os
from datetime import date
from html import escape

from . import coach as C
from . import metrics as M
from . import trends as T
from .analyze import _fetch
from .config import ROOT
from .strava_client import StravaError

REPORTS_DIR = ROOT / "reports"

# Amber→coral accent, matching the app icon.
ACCENT = "#F0662C"


def _hrmax_override() -> int | None:
    v = os.environ.get("HRMAX", "").strip()
    return int(v) if v.isdecimal() and int(v) > 0 else None


RAG_PILL_COLORS = {"green": ("#EAF3DE", "#27500A"),
                   "amber": ("#FAEEDA", "#633806"),
                   "red": ("#FCEBEB", "#791F1F")}


def _trajectory_clause(tr: "T.TrendReport | None") -> str:
    """Short direction phrase for the status badge, from the trend."""
    if tr is None:
        return ""
    proj_pts = [p for p in tr.points if p.projection_seconds is not None]
    if len(proj_pts) < 2:
        return ""
    if tr.improving and tr.projection_delta_seconds is not None:
        return (f"still closing — {M.fmt_duration(abs(tr.projection_delta_seconds))}"
                f" faster over {len(proj_pts)} wks")
    if tr.stagnating:
        return "flat last 3 wks"
    return "holding"


def _rag_pill_html(report: "C.CoachReport") -> str:
    if report.rag not in RAG_PILL_COLORS:   # e.g. post-race "none" — no pill
        return ""
    bg, fg = RAG_PILL_COLORS[report.rag]
    return (f'<div style="display:inline-block;background:{bg};color:{fg};'
            f'font-weight:600;font-size:13px;padding:4px 12px;'
            f'border-radius:999px;margin-bottom:14px;">'
            f'{escape(report.rag_label)}</div>')


def _predictions_note(rt: "M.RaceTimes") -> str:
    """Provenance line for the predicted-times table (plain text)."""
    if rt.has_hr_based and rt.threshold:
        tp = rt.threshold.pace_per_km_s
        pace = f"{int(tp // 60)}:{int(tp % 60):02d}/km"
        has_marathon = any(p.distance_name == "Marathon" for p in rt.predictions)
        if has_marathon:
            scope = "recent" if rt.used_recent_only else "all-time"
            return (f"5K–half from your HR-threshold pace (~{pace}); "
                    f"marathon from {scope} efforts.")
        return f"5K–half from your HR-threshold pace (~{pace})."
    if rt.as_of:
        scope = "recent" if rt.used_recent_only else "all-time (stale)"
        return f"Based on {scope} efforts through {rt.as_of:%b %d}."
    return ""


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
    race_times = M.predict_race_times(runs, today,
                                      hrmax_override=_hrmax_override())
    trend = T.build_trend(runs, today)

    lines: list[str] = []
    lines.append(f"# Sub-3 Marathon Brief — {today:%b %d, %Y}")
    lines.append("")
    if r.rag in ("green", "amber", "red"):
        clause = _trajectory_clause(trend)
        suffix = f" · {clause}" if clause else ""
        lines.append(f"**Status: {r.rag.upper()} — {r.rag_label}{suffix}**")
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

    lines.extend(_trend_markdown(trend))
    lines.append("")

    lines.append("## Priorities")
    for i, rec in enumerate(r.recommendations, 1):
        lines.append(f"{i}. {rec}")
    lines.append("")

    lines.append("## Predicted race times")
    if race_times:
        lines.append("| Distance | Time | Pace |")
        lines.append("|---|---|---|")
        for rp in race_times.predictions:
            name = f"{rp.distance_name} (goal)" if rp.distance_name == "Marathon" \
                else rp.distance_name
            lines.append(f"| {name} | {M.fmt_duration(rp.seconds)} | "
                         f"{M.fmt_pace(rp.pace_per_mile)} |")
        note = _predictions_note(race_times)
        if note:
            lines.append("")
            lines.append(f"_{note}_")
    else:
        lines.append("_No qualifying best-effort data yet — log a hard effort._")
    lines.append("")

    lines.append("## Weekly volume")
    lines.append("| Week | Miles | Runs | Long |")
    lines.append("|---|---|---|---|")
    for w in weeks[-8:]:
        lines.append(f"| {w.week_start:%b %d} | {w.miles:.1f} | {w.runs} | "
                     f"{w.long_run_miles:.1f} |")
    lines.append("")

    return "\n".join(lines)


def _html_table(headers: list[str], rows: list[list[str]]) -> str:
    """A styled, email-safe HTML table with inline CSS."""
    th = "".join(
        f'<th style="text-align:left;padding:8px 10px;background:{ACCENT};'
        f'color:#ffffff;font-size:13px;font-weight:600;">{escape(h)}</th>'
        for h in headers)
    trs = []
    for row in rows:
        tds = "".join(
            f'<td style="padding:8px 10px;border-bottom:1px solid #eeeeee;'
            f'font-size:13px;color:#222222;">{escape(str(c))}</td>' for c in row)
        trs.append(f"<tr>{tds}</tr>")
    return ('<table role="presentation" cellpadding="0" cellspacing="0" '
            'style="width:100%;border-collapse:collapse;margin:8px 0 20px;">'
            f'<thead><tr>{th}</tr></thead><tbody>{"".join(trs)}</tbody></table>')


def _h2(text: str) -> str:
    return (f'<h2 style="font-size:16px;margin:0 0 4px;padding-bottom:4px;'
            f'border-bottom:2px solid {ACCENT};">{escape(text)}</h2>')


def _trend_markdown(tr: "T.TrendReport") -> list[str]:
    lines = ["## Trend — are you improving?"]
    proj_pts = [p for p in tr.points if p.projection_seconds is not None]
    if proj_pts:
        if tr.improving and tr.projection_delta_seconds is not None:
            status = (f"{M.fmt_duration(abs(tr.projection_delta_seconds))} faster "
                      f"over {len(proj_pts)} wks")
        elif tr.stagnating:
            status = "flat lately"
        else:
            status = "holding steady"
        # Trajectory (delta) only — the absolute projection is in the header.
        lines.append(f"- **Trajectory:** {status}")
    acw = f"{tr.acwr:.1f}" if tr.acwr is not None else "—"
    lines.append(f"- **Volume:** acute {tr.acute_miles:.0f} vs chronic "
                 f"{tr.chronic_miles:.0f} mi (A:C {acw})")
    lines.append(f"- **Long run:** {tr.peak_long_run:.0f} / "
                 f"{tr.long_run_target:.0f} mi target")
    if tr.acwr_status == "high":
        lines.append(f"- **Injury watch:** ramp high (A:C {acw}) — ease the jump.")
    elif tr.acwr_status == "low":
        lines.append(f"- **Note:** volume dropped (A:C {acw}) — detraining risk.")
    if tr.stagnating:
        lines.append(f"- **Stagnation:** projection flat over the last "
                     f"{T.STAGNATION_WEEKS} weeks.")
    gaps = [p for p in tr.points if p.gap_seconds is not None]
    if len(gaps) >= 2:
        spark = " · ".join(f"{p.gap_seconds / 60:.0f}" for p in gaps)
        lines.append(f"- **Gap to sub-3 (min), by week:** {spark}")
    return lines


def _bar_chart_html(bars: list, caption: str) -> str:
    """Email-safe vertical bar chart (table + divs with pixel heights).

    Gmail strips inline SVG, so bars are HTML cells. `bars` is a list of
    (value, x_label, top_label|None); bar height is proportional to value and
    `top_label` (if given) is printed above the bar.
    """
    hi = max((max(0.0, v) for v, _, _ in bars), default=0.0) or 1.0
    cells = []
    for value, x_label, top in bars:
        h = max(4, round(58 * max(0.0, value) / hi))
        top_html = (f'<div style="font-size:10px;color:#666666;'
                    f'margin-bottom:3px;">{escape(top)}</div>' if top else '')
        cells.append(
            f'<td style="vertical-align:bottom;text-align:center;padding:0 3px;">'
            f'{top_html}<div style="height:{h}px;max-width:40px;margin:0 auto;'
            f'background:{ACCENT};border-radius:2px 2px 0 0;"></div>'
            f'<div style="font-size:10px;color:#999999;margin-top:4px;">'
            f'{escape(x_label)}</div></td>')
    cap = (f'<div style="font-size:12px;color:#666666;margin:6px 0 2px;">'
           f'{escape(caption)}</div>' if caption else '')
    return (cap + '<table role="presentation" cellpadding="0" cellspacing="0" '
            'style="width:100%;border-collapse:collapse;">'
            f'<tr>{"".join(cells)}</tr></table>')


def _area_chart_html(values: list, labels: list, caption: str,
                     steps: int = 6) -> str:
    """Email-safe area/line chart. Gmail can't render SVG, so the line is
    approximated by interpolating between points into many thin, gapless
    table-cell bars — the silhouette reads as a filled line. `labels` are the
    x-axis labels for the original (pre-interpolation) points."""
    if not values:
        return (f'<div style="font-size:12px;color:#666666;margin:6px 0 2px;">'
                f'{escape(caption)}</div>' if caption else "")
    hi = max((max(0.0, v) for v in values), default=0.0) or 1.0
    # Interpolate consecutive points into `steps` sub-values each.
    interp = []
    for i in range(len(values) - 1):
        for k in range(steps):
            t = k / steps
            interp.append(values[i] * (1 - t) + values[i + 1] * t)
    interp.append(values[-1])
    cells = "".join(
        f'<td style="vertical-align:bottom;padding:0;">'
        f'<div style="height:{max(2, round(58 * max(0.0, v) / hi))}px;'
        f'background:{ACCENT};"></div></td>' for v in interp)
    label_cells = "".join(
        f'<td style="text-align:center;font-size:10px;color:#999999;'
        f'padding-top:4px;">{escape(lab)}</td>' for lab in labels)
    cap = (f'<div style="font-size:12px;color:#666666;margin:6px 0 2px;">'
           f'{escape(caption)}</div>' if caption else "")
    return (cap + '<table role="presentation" cellpadding="0" cellspacing="0" '
            'style="width:100%;border-collapse:collapse;">'
            f'<tr>{cells}</tr></table>'
            '<table role="presentation" cellpadding="0" cellspacing="0" '
            'style="width:100%;border-collapse:collapse;">'
            f'<tr>{label_cells}</tr></table>')


def _trend_bars_html(points: list) -> str:
    """Email-safe projection sparkline (gap to sub-3 per week)."""
    have = [p for p in points if p.gap_seconds is not None]
    if len(have) < 2:
        return ('<p style="font-size:13px;color:#666666;">'
                'Not enough history yet for a trend.</p>')
    bars = [(max(0.0, p.gap_seconds / 60), f"{p.week_start:%m/%d}", None)
            for p in have]
    return _bar_chart_html(bars, "Gap to sub-3 by week (shorter = closer)")


def _trend_html(tr: "T.TrendReport") -> str:
    proj_pts = [p for p in tr.points if p.projection_seconds is not None]
    parts = [_h2("Trend — are you improving?")]

    kpis = []
    if proj_pts:
        if tr.improving and tr.projection_delta_seconds is not None:
            val = escape(M.fmt_duration(abs(tr.projection_delta_seconds)))
            sub = (f'<span style="color:#0CA30C;">faster over '
                   f'{len(proj_pts)} wks</span>')
        elif tr.stagnating:
            val, sub = "flat", '<span style="color:#BA7517;">last 3 wks</span>'
        else:
            val, sub = "holding", '<span style="color:#888888;">steady</span>'
        # Trajectory (delta) — absolute projection lives in the header meta.
        kpis.append(("Trajectory", val, sub))
    kpis.append(("Weekly volume", f"{tr.acute_miles:.0f} mi",
                 f'A:C {tr.acwr:.1f}' if tr.acwr is not None else "A:C —"))
    pct = (tr.peak_long_run / tr.long_run_target * 100) if tr.long_run_target else 0
    kpis.append(("Longest run", f"{tr.peak_long_run:.0f} mi",
                 f"{pct:.0f}% to {tr.long_run_target:.0f}mi"))

    tds = "".join(
        f'<td style="width:33%;vertical-align:top;padding:0 6px;">'
        f'<div style="background:#f4f2ec;border-radius:8px;padding:10px 12px;">'
        f'<div style="font-size:12px;color:#8a8a8a;">{escape(label)}</div>'
        f'<div style="font-size:22px;font-weight:600;color:#1a1a1a;margin:2px 0;">'
        f'{val}</div><div style="font-size:12px;">{sub}</div></div></td>'
        for label, val, sub in kpis)
    parts.append('<table role="presentation" cellpadding="0" cellspacing="0" '
                 'style="width:100%;border-collapse:collapse;margin:8px 0 12px;">'
                 f'<tr>{tds}</tr></table>')

    parts.append(_trend_bars_html(tr.points))

    flags = []
    if tr.acwr_status == "high":
        flags.append(f"Volume ramp high (A:C {tr.acwr:.1f}) — ease the jump to "
                     f"avoid injury.")
    elif tr.acwr_status == "low":
        flags.append(f"Volume dropped (A:C {tr.acwr:.1f}) — watch for detraining.")
    if tr.stagnating:
        flags.append(f"Projection flat over the last {T.STAGNATION_WEEKS} weeks.")
    for msg in flags:
        parts.append('<div style="background:#faeeda;color:#633806;'
                     'padding:8px 12px;border-radius:8px;font-size:13px;'
                     f'margin-top:8px;">{escape(msg)}</div>')

    return "".join(parts)


def render_html(runs: list[dict], today: date,
                report: C.CoachReport | None = None) -> str:
    """Email-safe HTML brief, built directly from the CoachReport (not markdown).

    All CSS is inline, layout is table-based, no external assets — safe for
    mail clients. Light theme only.
    """
    r = report or C.build_report(runs, today)
    weeks = M.weekly_volume(runs)
    race_times = M.predict_race_times(runs, today,
                                      hrmax_override=_hrmax_override())
    trend = T.build_trend(runs, today)

    p: list[str] = []
    p.append('<!doctype html><html lang="en"><body '
             'style="margin:0;padding:0;background:#f4f4f4;">')
    p.append('<div style="max-width:600px;margin:0 auto;padding:24px;'
             'font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;'
             'color:#1a1a1a;background:#ffffff;">')

    p.append('<h1 style="margin:0 0 2px;font-size:20px;">Sub-3 Marathon Brief</h1>')
    p.append(f'<div style="color:#888888;font-size:13px;margin-bottom:16px;">'
             f'{escape(f"{today:%b %d, %Y}")}</div>')

    pill = _rag_pill_html(r)
    if pill:
        clause = _trajectory_clause(trend)
        extra = (f'<span style="font-size:12px;color:#888888;margin-left:8px;">'
                 f'{escape(clause)}</span>' if clause else "")
        p.append(pill + extra)
    p.append(f'<div style="background:#fff3e6;border-left:4px solid {ACCENT};'
             f'padding:12px 16px;border-radius:4px;font-weight:600;'
             f'margin-bottom:18px;">{escape(r.summary)}</div>')

    meta = [
        f'<b>Goal:</b> sub-3:00 at {escape(C.RACE_NAME)} '
        f'({escape(f"{C.RACE_DATE:%b %d}")}) — '
        f'{escape(M.fmt_pace(M.SUB3_PACE_PER_MILE))} for 26.2',
        f'<b>Phase:</b> {escape(r.phase)} ({r.weeks_to_race} weeks out)',
    ]
    if r.projection_seconds is not None:
        status = "inside sub-3" if r.on_track \
            else f"{M.fmt_duration(r.gap_seconds)} over"
        meta.append(f'<b>Projected finish:</b> '
                    f'{escape(M.fmt_duration(r.projection_seconds))} '
                    f'({escape(status)})')
    meta.append(f'<b>Recent volume:</b> {r.avg_mpw:.0f} mi/wk (4-wk avg) · '
                f'peak long run {r.peak_long_run:.0f} mi')
    p.append('<div style="font-size:14px;color:#444444;line-height:1.7;'
             'margin-bottom:20px;">' + "".join(f"<div>{m}</div>" for m in meta)
             + '</div>')

    p.append(_trend_html(trend))

    p.append(_h2("Priorities"))
    p.append('<ol style="font-size:14px;line-height:1.6;color:#222222;'
             'padding-left:20px;margin:8px 0 20px;">'
             + "".join(f'<li style="margin-bottom:6px;">{escape(rec)}</li>'
                       for rec in r.recommendations)
             + '</ol>')

    p.append(_h2("Predicted race times"))
    if race_times:
        rows = [[f"{rp.distance_name} (goal)" if rp.distance_name == "Marathon"
                 else rp.distance_name,
                 M.fmt_duration(rp.seconds), M.fmt_pace(rp.pace_per_mile)]
                for rp in race_times.predictions]
        p.append(_html_table(["Distance", "Time", "Pace"], rows))
        note = _predictions_note(race_times)
        if note:
            p.append('<p style="font-size:12px;color:#888888;margin:0 0 20px;">'
                     f'{escape(note)}</p>')
    else:
        p.append('<p style="font-size:14px;color:#666666;">'
                 'No qualifying best-effort data yet — log a hard effort.</p>')

    p.append(_h2("Weekly volume"))
    vol_weeks = weeks[-8:]
    if vol_weeks:
        p.append(_area_chart_html(
            [w.miles for w in vol_weeks],
            [f"{w.week_start:%m/%d}" for w in vol_weeks], "Miles per week"))
    else:
        p.append('<p style="font-size:14px;color:#666666;">'
                 'No runs logged yet.</p>')

    p.append('</div></body></html>')
    return "".join(p)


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
        html = render_html(runs, today, report)
        try:
            to = send_email(email_subject(report), md, html=html)
            print(f"Emailed brief to {to}")
        except Exception as exc:  # noqa: BLE001 — surface any delivery failure
            print(f"Email failed: {exc}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
