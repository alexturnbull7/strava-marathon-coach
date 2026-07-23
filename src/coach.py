"""Rule-based marathon coach: turns metrics into a prioritized verdict.

Pure and deterministic — encodes standard sub-3 marathon-prep principles
(volume, long-run progression, race calibration, periodization by weeks-out).
No network, no LLM, fully unit-testable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from statistics import mean

from . import metrics as M

# Goal.
RACE_NAME = "NYC Marathon"
RACE_DATE = date(2026, 11, 1)
GOAL_SECONDS = M.SUB3_SECONDS

# Sub-3 training targets (well-established rules of thumb).
TARGET_MPW = 55.0            # minimum sustained weekly volume
IDEAL_MPW = 65.0
TARGET_LONG_RUN = 20.0       # miles
# A recent race >= 10K gives a trustworthy marathon projection. Kept in sync
# with summarize_prediction's recency window (8 weeks) so the "no recent
# calibration" flag can't contradict the effort the projection actually used.
CALIBRATION_DISTANCES = {"10K", "Half-Marathon"}
CALIBRATION_DAYS = 56


@dataclass
class CoachReport:
    today: date
    weeks_to_race: int
    phase: str
    projection_seconds: float | None
    gap_seconds: float | None            # +ve = slower than goal
    on_track: bool
    avg_mpw: float
    peak_long_run: float
    has_recent_calibration: bool
    fastest_5k_pace: float | None        # sec/mi, a speed signal
    recommendations: list[str] = field(default_factory=list)
    summary: str = ""
    rag: str = "red"                     # "green" | "amber" | "red"
    rag_label: str = "Off target"


def _phase(weeks_to_race: int) -> str:
    if weeks_to_race < 1:
        return "Race week"
    if weeks_to_race < 3:
        return "Taper"
    if weeks_to_race <= 8:
        return "Sharpening"
    return "Base / build"


def _monday(d: date) -> date:
    return date.fromordinal(d.toordinal() - d.weekday())


# RAG thresholds on the projection gap (seconds), before the weeks-out buffer.
RAG_GREEN_BASE = 120     # within ~2 min of sub-3 (or under it)
RAG_AMBER_BASE = 480     # within ~8 min
RAG_SLACK_PER_WEEK = 15  # extra allowance per week to race
RAG_SLACK_MAX_WEEKS = 16
RAG_LABELS = {"green": "On track", "amber": "Closing the gap",
              "red": "Off target"}


def _rag(gap_seconds: float | None, weeks_to_race: int) -> tuple[str, str]:
    """Red/amber/green from the projection gap, with more slack far from race
    day (the buffer shrinks to ~0 in race week). No projection -> red."""
    if gap_seconds is None:
        return "red", RAG_LABELS["red"]
    slack = min(max(weeks_to_race, 0), RAG_SLACK_MAX_WEEKS) * RAG_SLACK_PER_WEEK
    if gap_seconds <= RAG_GREEN_BASE + slack:
        status = "green"
    elif gap_seconds <= RAG_AMBER_BASE + slack:
        status = "amber"
    else:
        status = "red"
    return status, RAG_LABELS[status]


def build_report(runs: list[dict], today: date) -> CoachReport:
    weeks = M.weekly_volume(runs)
    # Average full weeks only — exclude the in-progress current week, whose
    # partial mileage would otherwise deflate the average and trigger false
    # "build volume" advice.
    this_monday = _monday(today)
    full_weeks = [w for w in weeks if w.week_start != this_monday]
    recent = full_weeks[-4:] if full_weeks else []
    avg_mpw = mean(w.miles for w in recent) if recent else 0.0
    peak_long = max((w.long_run_miles for w in weeks), default=0.0)

    efforts = M.best_efforts(runs)
    preds = M.marathon_predictions(efforts)
    summary_pred = M.summarize_prediction(preds, today=today)
    proj = summary_pred.median_seconds if summary_pred else None
    gap = (proj - GOAL_SECONDS) if proj is not None else None
    on_track = gap is not None and gap <= 0

    days_to = (RACE_DATE - today).days
    is_past = days_to < 0
    weeks_to = max(0, days_to // 7)
    phase = "Race complete" if is_past else _phase(weeks_to)
    is_taper = not is_past and weeks_to < 3

    has_calib = any(
        e.source_date and (today - e.source_date).days <= CALIBRATION_DAYS
        for name, e in efforts.items() if name in CALIBRATION_DISTANCES
    )
    fastest_5k = efforts["5K"].pace_per_mile if "5K" in efforts else None

    recs: list[str] = []
    if is_past:
        recs.append(f"{RACE_NAME} has passed — set your next goal race so the "
                    f"tracker keeps working.")
    elif is_taper:
        if weeks_to == 0:
            recs.append("Race week — a few short strides to stay sharp, then rest, "
                        "sleep, and carb-load. Trust the training.")
        else:
            recs.append("Taper: cut volume ~40–50% over the final 2 weeks, keep a "
                        "few short marathon-pace efforts, prioritise sleep/fuel.")
        if gap is not None and gap > 0:
            recs.append(f"Goal pace {M.fmt_pace(M.SUB3_PACE_PER_MILE)} is ambitious "
                        f"on current fitness — plan a realistic backup split.")
    else:
        # Only claim the projection needs calibration if there IS a projection.
        if proj is not None and not has_calib:
            recs.append("Race a tune-up 10K or half in the next few weeks to "
                        "calibrate — the projection rests on shorter or older "
                        "efforts, which tend to flatter the marathon.")
        if peak_long < TARGET_LONG_RUN:
            recs.append(f"Extend the long run toward {TARGET_LONG_RUN:.0f} mi "
                        f"(peak so far {peak_long:.0f} mi) — marathon-specific "
                        f"endurance is the main sub-3 limiter here.")
        if avg_mpw < TARGET_MPW and recent:
            recs.append(f"Build weekly volume toward {TARGET_MPW:.0f}–"
                        f"{IDEAL_MPW:.0f} mi (recent avg {avg_mpw:.0f} mi/wk).")
        if gap is not None and gap > 0:
            recs.append(f"Rehearse goal pace ({M.fmt_pace(M.SUB3_PACE_PER_MILE)}) "
                        f"in long runs to close the {M.fmt_duration(gap)} gap.")
        if on_track:
            # Lead with the positive framing; endurance items below reinforce it.
            recs.insert(0, "Projection is inside sub-3 — hold consistency and "
                           "sharpen with marathon-pace work to lock it in.")

    # Summary line.
    if is_past:
        summary = (f"{RACE_NAME} ({RACE_DATE:%b %d}) has passed — time to pick the "
                   f"next target.")
    elif proj is None:
        summary = ("Not enough recent race-effort data to project a finish time — "
                   "log a hard 5K–half to get a read.")
    elif on_track:
        summary = (f"{weeks_to} wks out — projecting {M.fmt_duration(proj)}, "
                   f"inside sub-3. Endurance work to lock it in.")
    else:
        summary = (f"{weeks_to} wks out — projecting {M.fmt_duration(proj)}, "
                   f"{M.fmt_duration(gap)} over sub-3. Speed's there; "
                   f"endurance is the gap.")

    rag, rag_label = _rag(gap, weeks_to)
    if is_past:
        rag, rag_label = "none", "Race complete"   # no live verdict post-race

    return CoachReport(
        today=today, weeks_to_race=weeks_to, phase=phase,
        projection_seconds=proj, gap_seconds=gap, on_track=on_track,
        avg_mpw=avg_mpw, peak_long_run=peak_long,
        has_recent_calibration=has_calib, fastest_5k_pace=fastest_5k,
        recommendations=recs, summary=summary, rag=rag, rag_label=rag_label,
    )
