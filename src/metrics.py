"""Pure analysis functions — no network, no IO. Fully unit-testable.

Everything here takes already-fetched Strava dicts / plain numbers and returns
plain numbers or small dataclasses.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

METERS_PER_MILE = 1609.344
MARATHON_M = 42195.0
SUB3_SECONDS = 3 * 3600            # 3:00:00
# Target marathon pace for sub-3: 10800s / 26.2188mi = 411.9 s/mi ~ 6:52/mi.
SUB3_PACE_PER_MILE = SUB3_SECONDS / (MARATHON_M / METERS_PER_MILE)

RIEGEL_EXPONENT = 1.06
RUN_TYPES = {"Run", "TrailRun"}

# Best-effort distances (Strava names) used for race prediction, in meters.
# Sub-mile efforts are excluded — Riegel from them badly over-predicts.
PREDICTION_DISTANCES = {
    "1 mile": 1609.344,
    "5K": 5000.0,
    "10K": 10000.0,
    "Half-Marathon": 21097.5,
}


# -- formatting -------------------------------------------------------------

def fmt_pace(sec_per_mile: float) -> str:
    if sec_per_mile <= 0:
        return "-"
    m, s = divmod(round(sec_per_mile), 60)
    return f"{m}:{s:02d}/mi"


def fmt_duration(seconds: float) -> str:
    seconds = round(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def pace_per_mile(distance_m: float, seconds: float) -> float:
    """Seconds per mile. 0 if inputs are non-positive."""
    if distance_m <= 0 or seconds <= 0:
        return 0.0
    return seconds / (distance_m / METERS_PER_MILE)


def miles(distance_m: float) -> float:
    return distance_m / METERS_PER_MILE


# -- volume & long runs -----------------------------------------------------

def _run_date(activity: dict) -> date | None:
    raw = activity.get("start_date_local") or ""
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        # Fall back to leading YYYY-MM-DD.
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None


def _week_start(d: date) -> date:
    """Monday of the week containing d."""
    return date.fromordinal(d.toordinal() - d.weekday())


@dataclass
class WeekVolume:
    week_start: date
    miles: float
    runs: int
    long_run_miles: float


def weekly_volume(runs: list[dict]) -> list[WeekVolume]:
    """Per-week mileage, run count, and longest run, oldest week first."""
    buckets: dict[date, list[dict]] = {}
    for r in runs:
        d = _run_date(r)
        if d is None:
            continue
        buckets.setdefault(_week_start(d), []).append(r)
    if not buckets:
        return []
    weeks = []
    first, last = min(buckets), max(buckets)
    ws = first
    while ws <= last:
        rs = buckets.get(ws, [])
        dists = [miles(r.get("distance", 0)) for r in rs]
        weeks.append(WeekVolume(
            week_start=ws,
            miles=sum(dists),
            runs=len(rs),
            long_run_miles=max(dists) if dists else 0.0,
        ))
        ws = ws + timedelta(days=7)   # gap-fill zero-mileage weeks
    return weeks


# -- lap / interval analysis ------------------------------------------------

@dataclass
class WorkoutBreakdown:
    is_intervals: bool
    work_pace_per_mile: float = 0.0   # distance-weighted pace of the work reps
    rep_count: int = 0                # number of distinct rep segments
    work_miles: float = 0.0


def classify_workout(laps: list[dict],
                     fast_factor: float = 1.10,
                     min_work_m: float = 300.0,
                     recovery_factor: float = 1.4) -> WorkoutBreakdown:
    """Detect interval reps among laps and report their true working pace.

    A genuine interval session isn't just "some fast laps" — it's fast reps
    *separated by recovery*. We therefore require:
      1. Work laps: pace within `fast_factor` of a robust fast anchor (median
         of the fastest few laps, so one GPS-spiked lap can't skew it) and at
         least `min_work_m` long (excludes short recovery/stride laps).
      2. >=2 distinct rep segments (maximal contiguous runs of work laps), so a
         single continuous tempo block is not called "reps".
      3. Genuine recovery between reps: laps sitting between rep segments that
         are >= `recovery_factor` x the work pace (a real jog/rest), at least
         one per gap.
    This fires on 5x1k (isolated fast reps + slow jog recoveries) but rejects
    races and steady long runs (contiguous, no slow recovery laps between).
    """
    valid = [(l.get("distance", 0.0), l.get("moving_time", 0.0))
             for l in laps
             if l.get("distance", 0) > 0 and l.get("moving_time", 0) > 0]
    if len(valid) < 3:
        return WorkoutBreakdown(is_intervals=False)

    paces = [pace_per_mile(d, t) for d, t in valid]
    # Robust fast anchor: median of the fastest min(3, n) laps.
    k = min(3, len(paces))
    anchor = statistics.median(sorted(paces)[:k])
    threshold = anchor * fast_factor

    is_work = [paces[i] <= threshold and valid[i][0] >= min_work_m
               for i in range(len(valid))]
    work_idx = [i for i, w in enumerate(is_work) if w]
    if len(work_idx) < 2:
        return WorkoutBreakdown(is_intervals=False)

    work_dist = sum(valid[i][0] for i in work_idx)
    work_time = sum(valid[i][1] for i in work_idx)
    work_pace = pace_per_mile(work_dist, work_time)

    # Count contiguous rep segments and the recovery laps separating them.
    segments = sum(1 for i in work_idx if i == work_idx[0] or not is_work[i - 1])
    recovery_between = sum(
        1 for i in range(work_idx[0] + 1, work_idx[-1])
        if not is_work[i] and paces[i] >= work_pace * recovery_factor
    )
    if segments < 2 or recovery_between < segments - 1:
        return WorkoutBreakdown(is_intervals=False)

    return WorkoutBreakdown(
        is_intervals=True,
        work_pace_per_mile=work_pace,
        rep_count=segments,
        work_miles=miles(work_dist),
    )


# -- best efforts & race prediction -----------------------------------------

@dataclass
class Effort:
    distance_name: str
    distance_m: float
    seconds: float
    source: str = ""          # activity name
    source_date: date | None = None

    @property
    def pace_per_mile(self) -> float:
        return pace_per_mile(self.distance_m, self.seconds)


def best_efforts(detailed_runs: list[dict]) -> dict[str, Effort]:
    """Fastest continuous effort at each prediction distance across all runs.

    The fastest effort at a given distance naturally comes from a continuous
    tempo/steady run, not an interval day (whose long best-efforts are polluted
    by recovery jogs), so simply taking the minimum time is self-cleaning.
    """
    best: dict[str, Effort] = {}
    for run in detailed_runs:
        rdate = _run_date(run)
        rname = run.get("name", "")
        for be in run.get("best_efforts") or []:
            name = be.get("name")
            if name not in PREDICTION_DISTANCES:
                continue
            # Elapsed time is the real "time to cover the distance"; moving_time
            # strips mid-effort pauses and biases the projection optimistically.
            secs = be.get("elapsed_time") or be.get("moving_time") or 0
            if secs <= 0:
                continue
            cur = best.get(name)
            if cur is None or secs < cur.seconds:
                best[name] = Effort(
                    distance_name=name,
                    distance_m=PREDICTION_DISTANCES[name],
                    seconds=secs,
                    source=rname,
                    source_date=rdate,
                )
    return best


def riegel(t1_seconds: float, d1_m: float, d2_m: float,
           exponent: float = RIEGEL_EXPONENT) -> float:
    """Predict time for d2 from a known effort (t1, d1)."""
    return t1_seconds * (d2_m / d1_m) ** exponent


@dataclass
class Prediction:
    from_effort: Effort
    marathon_seconds: float

    @property
    def marathon_pace_per_mile(self) -> float:
        return pace_per_mile(MARATHON_M, self.marathon_seconds)


def marathon_predictions(efforts: dict[str, Effort]) -> list[Prediction]:
    """Riegel marathon projection from each available effort, longest first."""
    preds = [
        Prediction(from_effort=e,
                   marathon_seconds=riegel(e.seconds, e.distance_m, MARATHON_M))
        for e in efforts.values()
    ]
    preds.sort(key=lambda p: p.from_effort.distance_m, reverse=True)
    return preds


@dataclass
class PredictionSummary:
    median_seconds: float
    low_seconds: float           # fastest (best) projection
    high_seconds: float          # slowest projection
    n_efforts: int
    used_recent_only: bool       # True if recency filter left >=1 effort
    basis: list[Prediction]      # the efforts the median was computed from


def summarize_prediction(preds: list[Prediction],
                         today: date | None = None,
                         recent_days: int = 56) -> PredictionSummary | None:
    """Robust headline: median projection, resistant to one stale/soft outlier.

    If `today` is given, prefer efforts from the last `recent_days`; fall back
    to all efforts (flagging staleness) when none are recent. The median (not
    the longest effort) is the headline so a single old, sub-maximal race can't
    dominate.
    """
    if not preds:
        return None
    used_recent = False
    basis = preds
    if today is not None:
        cutoff = today - timedelta(days=recent_days)
        recent = [p for p in preds if p.from_effort.source_date
                  and p.from_effort.source_date >= cutoff]
        if recent:
            basis, used_recent = recent, True
    secs = [p.marathon_seconds for p in basis]
    return PredictionSummary(
        median_seconds=statistics.median(secs),
        low_seconds=min(secs),
        high_seconds=max(secs),
        n_efforts=len(basis),
        used_recent_only=used_recent,
        basis=basis,
    )


# Standard race distances we predict times for, shortest first (meters).
RACE_DISTANCES = [
    ("5K", 5000.0),
    ("10K", 10000.0),
    ("Half-Marathon", 21097.5),
    ("Marathon", MARATHON_M),
]


@dataclass
class RacePrediction:
    distance_name: str
    distance_m: float
    seconds: float

    @property
    def pace_per_mile(self) -> float:
        return pace_per_mile(self.distance_m, self.seconds)


@dataclass
class RaceTimes:
    predictions: list[RacePrediction]   # one per RACE_DISTANCES, shortest first
    as_of: date | None                  # latest effort date used (provenance)
    used_recent_only: bool

    def __bool__(self) -> bool:
        return bool(self.predictions)


def predict_race_times(runs: list[dict], today: date | None = None,
                       recent_days: int = 56) -> RaceTimes:
    """Predicted time + pace for each standard race distance from current fitness.

    For each distance, the prediction is the MEDIAN of Riegel projections from
    efforts at or below that distance (Riegel is only valid extrapolating
    longer-from-shorter), robust to a single stale or sub-maximal effort, and
    floored at any actual effort at that distance so it never reads slower than
    a demonstrated result. Prefers efforts from the last `recent_days`, falling
    back to all efforts (flagged) when none are recent. Empty when no efforts.

    (Strava's own Performance Predictions are mobile-only and not exposed in the
    public API, so this is our transparent Riegel-based equivalent.)
    """
    efforts = list(best_efforts(runs).values())
    if not efforts:
        return RaceTimes(predictions=[], as_of=None, used_recent_only=False)

    used_recent = False
    src = efforts
    if today is not None:
        cutoff = today - timedelta(days=recent_days)
        recent = [e for e in efforts if e.source_date and e.source_date >= cutoff]
        if recent:
            src, used_recent = recent, True

    preds = []
    for name, dist in RACE_DISTANCES:
        # Riegel only holds extrapolating longer-from-shorter, so predict each
        # distance from efforts at or below it (fall back to all if none exist).
        eligible = [e for e in src if e.distance_m <= dist] or src
        secs = statistics.median(
            [riegel(e.seconds, e.distance_m, dist) for e in eligible])
        # Never predict slower than an actual recent effort at this distance.
        same = next((e for e in src if abs(e.distance_m - dist) < 1.0), None)
        if same is not None:
            secs = min(secs, float(same.seconds))
        preds.append(RacePrediction(distance_name=name, distance_m=dist,
                                    seconds=secs))
    as_of = max((e.source_date for e in src if e.source_date), default=None)
    return RaceTimes(predictions=preds, as_of=as_of, used_recent_only=used_recent)
