"""Tests for retrospective trend analysis."""
import unittest
from datetime import date

from src import metrics as M
from src import trends as T


def run(d, mi, efforts=None):
    r = {"start_date_local": f"{d}T07:00:00Z", "distance": mi * M.METERS_PER_MILE}
    if efforts:
        r["best_efforts"] = [{"name": n, "elapsed_time": e, "moving_time": e}
                             for n, e in efforts]
    return r


# Five consecutive weeks of data; `today` sits well after the last data week
# so every data week is "completed".
WEEK_MONDAYS = ["2026-07-06", "2026-07-13", "2026-07-20", "2026-07-27", "2026-08-03"]
TODAY = date(2026, 8, 20)


def weeks_with_miles(miles, efforts_by_week=None):
    runs = []
    for i, (d, mi) in enumerate(zip(WEEK_MONDAYS, miles)):
        eff = (efforts_by_week or {}).get(i)
        runs.append(run(d, mi, eff))
    return runs


class TestStructure(unittest.TestCase):
    def test_points_ordered(self):
        tr = T.build_trend(weeks_with_miles([30, 30, 30, 30, 40]), TODAY)
        self.assertEqual(len(tr.points), 5)
        starts = [p.week_start for p in tr.points]
        self.assertEqual(starts, sorted(starts))
        self.assertAlmostEqual(tr.acute_miles, 40, places=3)

    def test_window_caps_number_of_weeks(self):
        tr = T.build_trend(weeks_with_miles([30, 30, 30, 30, 40]), TODAY, weeks=3)
        self.assertEqual(len(tr.points), 3)

    def test_in_progress_week_excluded(self):
        # 07-20 is a Monday and the week containing today (07-22, a Wed).
        runs = [run("2026-07-06", 40), run("2026-07-13", 50), run("2026-07-20", 12)]
        tr = T.build_trend(runs, date(2026, 7, 22))
        starts = [p.week_start for p in tr.points]
        self.assertNotIn(date(2026, 7, 20), starts)   # current week dropped
        self.assertAlmostEqual(tr.acute_miles, 50)    # last COMPLETED week, not 12


class TestACWR(unittest.TestCase):
    def test_high_ratio_flags_injury(self):
        tr = T.build_trend(weeks_with_miles([30, 30, 30, 30, 60]), TODAY)
        self.assertEqual(tr.acwr_status, "high")   # 60 / 37.5 = 1.6
        self.assertGreater(tr.acwr, 1.5)

    def test_low_ratio_flags_detraining(self):
        tr = T.build_trend(weeks_with_miles([60, 60, 60, 60, 20]), TODAY)
        self.assertEqual(tr.acwr_status, "low")     # 20 / 50 = 0.4

    def test_balanced_ratio_ok(self):
        tr = T.build_trend(weeks_with_miles([40, 40, 40, 40, 44]), TODAY)
        self.assertEqual(tr.acwr_status, "ok")

    def test_trailing_rest_week_is_unknown_not_detraining(self):
        # Ran 07-06 and the current week 07-20; 07-13 is a gap-filled 0 week and
        # becomes the last completed week. acute==0 must be "unknown", not "low".
        runs = [run("2026-07-06", 40), run("2026-07-20", 12)]
        tr = T.build_trend(runs, date(2026, 7, 22))
        self.assertEqual(tr.acwr_status, "unknown")


class TestProjectionTrend(unittest.TestCase):
    def test_improving_when_recent_effort_faster(self):
        runs = weeks_with_miles(
            [30, 30, 30, 30, 40],
            {0: [("5K", 1300)], 4: [("5K", 1150)]})  # slower early, faster late
        tr = T.build_trend(runs, TODAY)
        self.assertTrue(tr.improving)
        self.assertFalse(tr.stagnating)
        self.assertLess(tr.projection_delta_seconds, 0)  # gap shrank
        # No future leak: the earliest week saw only the slow effort, so its
        # projection is slower than the latest week's.
        proj = [p.projection_seconds for p in tr.points
                if p.projection_seconds is not None]
        self.assertGreater(proj[0], proj[-1])

    def test_stagnating_when_projection_flat(self):
        runs = weeks_with_miles([40, 40, 40, 40, 40], {0: [("5K", 1200)]})
        tr = T.build_trend(runs, TODAY)
        self.assertFalse(tr.improving)
        self.assertTrue(tr.stagnating)


class TestSparse(unittest.TestCase):
    def test_single_week_no_efforts_does_not_crash(self):
        tr = T.build_trend([run("2026-07-06", 8)], TODAY)
        self.assertEqual(tr.acwr_status, "unknown")
        self.assertFalse(tr.improving)
        self.assertFalse(tr.stagnating)
        self.assertTrue(all(p.projection_seconds is None for p in tr.points))

    def test_empty(self):
        tr = T.build_trend([], TODAY)
        self.assertEqual(tr.points, [])
        self.assertEqual(tr.acwr_status, "unknown")


if __name__ == "__main__":
    unittest.main()
