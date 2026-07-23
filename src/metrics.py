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


# --- HR-aware threshold model -------------------------------------------
# A lap counts toward threshold-pace estimation if its average HR sits in this
# band (fraction of HRmax) and it's long enough — and it isn't run on tired legs.
THRESHOLD_HR_LO_FRAC = 0.86
THRESHOLD_HR_HI_FRAC = 0.93
MIN_THRESHOLD_LAP_M = 1000.0
FRESH_LEG_M = 8000.0          # laps beyond this far into a run are "fatigued"
LONG_RUN_M = 20000.0          # whole runs longer than this are excluded
MIN_THRESHOLD_LAPS = 3        # need at least this many to trust the estimate
# Lactate threshold ~ the pace you could hold for ~1 hour of racing.
THRESHOLD_RACE_SECONDS = 3600.0


HR_PLAUSIBLE_MIN = 100
HR_PLAUSIBLE_MAX = 226
HR_SPIKE_MARGIN = 12          # a top reading this far above the next = sensor spike


def estimate_hrmax(runs: list[dict], override: int | None = None) -> int | None:
    """Max HR: an explicit override, else the highest recorded across runs, made
    robust two ways: drop physiologically implausible readings, and discard a
    single extreme top outlier (a lone reading >HR_SPIKE_MARGIN above the next),
    which is almost always a sensor spike rather than a real max — so it can't
    silently inflate the band and disable the HR-threshold model.
    """
    if override:
        return int(override)
    seen = sorted((int(r["max_heartrate"]) for r in runs
                   if r.get("max_heartrate")
                   and HR_PLAUSIBLE_MIN <= r["max_heartrate"] <= HR_PLAUSIBLE_MAX),
                  reverse=True)
    if not seen:
        return None
    if len(seen) >= 2 and seen[0] > seen[1] + HR_SPIKE_MARGIN:
        return seen[1]
    return seen[0]


@dataclass
class ThresholdEstimate:
    pace_per_km_s: float     # seconds per km at threshold
    n_laps: int              # qualifying laps behind the estimate


def estimate_threshold_pace(runs: list[dict],
                            hrmax: int | None) -> ThresholdEstimate | None:
    """Threshold pace from HR-labelled tempo laps.

    Counts laps whose avg HR sits in the threshold band, that are long enough,
    and that were run on fresh legs (early in a non-long run) — so HR-drift and
    marathon-pace long-run laps don't drag the estimate slow. Median of the
    qualifying lap paces; None when there isn't enough signal.
    """
    if not hrmax:
        return None
    lo, hi = THRESHOLD_HR_LO_FRAC * hrmax, THRESHOLD_HR_HI_FRAC * hrmax
    paces: list[float] = []
    for r in runs:
        total = r.get("distance", 0) or 0
        cum = 0.0
        for lap in r.get("laps") or []:
            dist = lap.get("distance", 0) or 0
            secs = lap.get("moving_time", 0) or 0
            hr = lap.get("average_heartrate")
            before, cum = cum, cum + dist
            if not (hr and dist >= MIN_THRESHOLD_LAP_M and secs > 0):
                continue
            if not (lo <= hr <= hi):
                continue
            if before > FRESH_LEG_M or total > LONG_RUN_M:   # fatigue discount
                continue
            paces.append(secs / (dist / 1000.0))
    if len(paces) < MIN_THRESHOLD_LAPS:
        return None
    return ThresholdEstimate(pace_per_km_s=statistics.median(paces),
                             n_laps=len(paces))


def threshold_race_prediction(threshold: ThresholdEstimate,
                              distance_m: float) -> float:
    """Predict a race time at `distance_m` from threshold pace.

    Treats threshold pace as a ~1-hour race effort (its physiological
    definition) and Riegel-extrapolates from that virtual race.
    """
    virtual_m = THRESHOLD_RACE_SECONDS / (threshold.pace_per_km_s / 1000.0)
    return riegel(THRESHOLD_RACE_SECONDS, virtual_m, distance_m)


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
    hr_based: bool = False   # from the HR-threshold model vs. effort-based Riegel

    @property
    def pace_per_mile(self) -> float:
        return pace_per_mile(self.distance_m, self.seconds)


@dataclass
class RaceTimes:
    predictions: list[RacePrediction]   # one per RACE_DISTANCES, shortest first
    as_of: date | None                  # latest effort date used (provenance)
    used_recent_only: bool
    threshold: ThresholdEstimate | None = None

    def __bool__(self) -> bool:
        return bool(self.predictions)

    @property
    def has_hr_based(self) -> bool:
        return any(p.hr_based for p in self.predictions)


def predict_race_times(runs: list[dict], today: date | None = None,
                       recent_days: int = 56,
                       hrmax_override: int | None = None) -> RaceTimes:
    """Predicted time + pace for each standard race distance from current fitness.

    5K/10K/half use the HR-threshold model when a threshold pace can be
    estimated (see `estimate_threshold_pace`) — this captures fitness that
    sub-maximal continuous segments miss. The marathon (and any distance when no
    threshold is available) uses the effort-based Riegel method: the median of
    projections from efforts at or below the target, floored at any actual
    same-distance effort. Prefers efforts from the last `recent_days`.

    (Strava's own Performance Predictions are mobile-only and not exposed in the
    public API, so this is our transparent equivalent.)
    """
    efforts = list(best_efforts(runs).values())
    hrmax = estimate_hrmax(runs, hrmax_override)
    threshold = estimate_threshold_pace(runs, hrmax)
    if not efforts and threshold is None:
        return RaceTimes([], None, False, None)

    used_recent = False
    src = efforts
    if today is not None and efforts:
        cutoff = today - timedelta(days=recent_days)
        recent = [e for e in efforts if e.source_date and e.source_date >= cutoff]
        if recent:
            src, used_recent = recent, True

    # Sanity guard: the HR-threshold predictions must come out faster than the
    # effort-based marathon. If they don't, the threshold estimate is
    # unreliable (e.g. only slow laps qualified) — fall back to effort-based
    # for every distance rather than render a nonsensical (half > marathon) table.
    if threshold is not None and src:
        mara = _effort_prediction(src, MARATHON_M)
        if mara is not None and threshold_race_prediction(threshold, 21097.5) >= mara:
            threshold = None

    preds = []
    for name, dist in RACE_DISTANCES:
        # HR-threshold model for the speed/threshold-limited distances.
        if threshold is not None and name != "Marathon":
            preds.append(RacePrediction(name, dist,
                         threshold_race_prediction(threshold, dist),
                         hr_based=True))
            continue
        # Effort-based Riegel (marathon, or any distance lacking a threshold).
        secs = _effort_prediction(src, dist)
        if secs is None:
            continue
        preds.append(RacePrediction(name, dist, secs, hr_based=False))

    as_of = (max((e.source_date for e in src if e.source_date), default=None)
             if src else None)
    return RaceTimes(preds, as_of, used_recent, threshold)


def _effort_prediction(src: list, distance_m: float) -> float | None:
    """Effort-based Riegel prediction: median over efforts at/below the target,
    floored at any actual same-distance effort. None when there are no efforts."""
    if not src:
        return None
    eligible = [e for e in src if e.distance_m <= distance_m] or src
    secs = statistics.median(
        [riegel(e.seconds, e.distance_m, distance_m) for e in eligible])
    same = next((e for e in src if abs(e.distance_m - distance_m) < 1.0), None)
    if same is not None:
        secs = min(secs, float(same.seconds))
    return secs
