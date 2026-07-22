"""Retrospective trend analysis — 'am I improving?'.

Pure, no IO. Reconstructs a week-by-week view from existing run data:
- the marathon projection as it would have looked at the end of each week
  (retrospective — from best-efforts available up to that week),
- weekly volume and long run,
- acute:chronic workload ratio (injury-risk ramp rate),
- long-run progression vs target,
- stagnation (projection not improving over the last few weeks).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import mean

from . import metrics as M
from .coach import TARGET_LONG_RUN

CHRONIC_WEEKS = 4              # trailing window for the "chronic" workload
ACWR_HIGH = 1.5               # above this = injury-risk spike
ACWR_LOW = 0.8                # below this = detraining
STAGNATION_WEEKS = 3          # window over which we expect improvement
IMPROVEMENT_EPSILON = 30      # seconds; smaller gains count as "flat"


@dataclass
class WeekPoint:
    week_start: date
    miles: float
    long_run_miles: float
    projection_seconds: float | None   # retrospective marathon projection
    gap_seconds: float | None          # projection - sub-3 goal (+ = slower)


@dataclass
class TrendReport:
    points: list[WeekPoint]            # completed weeks, oldest -> newest
    acute_miles: float
    chronic_miles: float
    acwr: float | None
    acwr_status: str                   # "high" | "low" | "ok" | "unknown"
    peak_long_run: float
    long_run_target: float
    improving: bool                    # projection faster now than at window start
    projection_delta_seconds: float | None  # latest - earliest (neg = faster)
    stagnating: bool                   # no improvement over last STAGNATION_WEEKS


def _monday(d: date) -> date:
    return date.fromordinal(d.toordinal() - d.weekday())


def _projection_as_of(runs: list[dict], as_of: date) -> float | None:
    """Median Riegel marathon projection using only efforts on/before `as_of`."""
    subset = [r for r in runs
              if (rd := M._run_date(r)) is not None and rd <= as_of]
    preds = M.marathon_predictions(M.best_efforts(subset))
    summary = M.summarize_prediction(preds, today=as_of)
    return summary.median_seconds if summary else None


def build_trend(runs: list[dict], today: date, weeks: int = 8) -> TrendReport:
    all_weeks = M.weekly_volume(runs)   # gap-filled, oldest -> newest
    # Only completed weeks — drop the in-progress current week.
    this_monday = _monday(today)
    completed = [w for w in all_weeks if w.week_start != this_monday]
    window = completed[-weeks:]

    points: list[WeekPoint] = []
    for w in window:
        week_end = w.week_start + timedelta(days=6)
        proj = _projection_as_of(runs, week_end)
        gap = (proj - M.SUB3_SECONDS) if proj is not None else None
        points.append(WeekPoint(week_start=w.week_start, miles=w.miles,
                                long_run_miles=w.long_run_miles,
                                projection_seconds=proj, gap_seconds=gap))

    # Acute:chronic workload ratio. Uncoupled: chronic is the block of weeks
    # BEFORE the acute week, so a genuine spike isn't dampened by including
    # itself. A trailing rest/gap week (acute == 0) is "unknown", not a false
    # detraining alarm.
    acute = completed[-1].miles if completed else 0.0
    prior = completed[-(CHRONIC_WEEKS + 1):-1]
    chronic = mean(w.miles for w in prior) if prior else 0.0
    if not prior or chronic <= 0 or acute <= 0:
        acwr, acwr_status = None, "unknown"
    else:
        acwr = acute / chronic
        acwr_status = ("high" if acwr > ACWR_HIGH
                       else "low" if acwr < ACWR_LOW else "ok")

    peak_long = max((w.long_run_miles for w in all_weeks), default=0.0)

    # Improvement over the whole window, and stagnation over the recent window.
    proj_pts = [p for p in points if p.gap_seconds is not None]
    if len(proj_pts) >= 2:
        delta = proj_pts[-1].gap_seconds - proj_pts[0].gap_seconds
        improving = delta < -IMPROVEMENT_EPSILON
    else:
        delta, improving = None, False

    recent = [p for p in points[-STAGNATION_WEEKS:] if p.gap_seconds is not None]
    if len(recent) >= 2:
        recent_delta = recent[-1].gap_seconds - recent[0].gap_seconds
        # Only "stagnating" if flat recently AND not improving overall — avoids
        # simultaneously reporting "faster over 8 wks" and "stagnating".
        stagnating = recent_delta >= -IMPROVEMENT_EPSILON and not improving
    else:
        stagnating = False   # not enough data to claim stagnation

    return TrendReport(
        points=points, acute_miles=acute, chronic_miles=chronic,
        acwr=acwr, acwr_status=acwr_status,
        peak_long_run=peak_long, long_run_target=TARGET_LONG_RUN,
        improving=improving, projection_delta_seconds=delta,
        stagnating=stagnating,
    )
