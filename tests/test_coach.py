"""Unit tests for the rule-based coach."""
import unittest
from datetime import date

from src import coach as C
from src.metrics import METERS_PER_MILE


def run(d, mi, efforts=None):
    r = {"start_date_local": f"{d}T07:00:00Z", "distance": mi * METERS_PER_MILE}
    if efforts:
        r["best_efforts"] = [{"name": n, "elapsed_time": e, "moving_time": e}
                             for n, e in efforts]
    return r


class TestPhase(unittest.TestCase):
    def test_phase_boundaries(self):
        self.assertEqual(C._phase(14), "Base / build")
        self.assertEqual(C._phase(8), "Sharpening")
        self.assertEqual(C._phase(3), "Sharpening")
        self.assertEqual(C._phase(2), "Taper")
        self.assertEqual(C._phase(0), "Race week")


class TestBehindInBase(unittest.TestCase):
    def setUp(self):
        today = date(2026, 7, 21)   # 14 weeks out
        runs = [
            run("2026-07-06", 16),
            run("2026-07-13", 16, [("5K", 1204)]),   # ~3:12 projection
            run("2026-07-15", 6),
        ]
        self.r = C.build_report(runs, today)
        self.recs = " ".join(self.r.recommendations)

    def test_phase_and_weeks(self):
        self.assertEqual(self.r.weeks_to_race, 14)
        self.assertEqual(self.r.phase, "Base / build")

    def test_projection_behind(self):
        self.assertFalse(self.r.on_track)
        self.assertGreater(self.r.gap_seconds, 0)

    def test_recommends_calibration_longrun_volume(self):
        self.assertIn("tune-up", self.recs)          # no recent 10K/half
        self.assertIn("long run", self.recs)         # peak 16 < 20
        self.assertIn("volume", self.recs)           # low mpw
        self.assertFalse(self.r.has_recent_calibration)


class TestCalibrationDetected(unittest.TestCase):
    def test_recent_10k_suppresses_calibration_rec(self):
        today = date(2026, 7, 21)
        runs = [run("2026-07-14", 8, [("10K", 2515)])]  # recent 10K
        r = C.build_report(runs, today)
        self.assertTrue(r.has_recent_calibration)
        self.assertNotIn("tune-up", " ".join(r.recommendations))


class TestOnTrack(unittest.TestCase):
    def test_fast_effort_is_on_track(self):
        today = date(2026, 7, 21)
        runs = [run(f"2026-07-{d:02d}", 12) for d in (1, 8, 15)]
        runs.append(run("2026-07-16", 22, [("10K", 2200)]))  # ~2:49 projection
        r = C.build_report(runs, today)
        self.assertTrue(r.on_track)
        self.assertLessEqual(r.gap_seconds, 0)
        self.assertIn("inside sub-3", r.summary)


class TestTaper(unittest.TestCase):
    def test_taper_phase_recs(self):
        today = date(2026, 10, 25)   # ~1 week out
        runs = [run("2026-10-18", 10, [("5K", 1204)])]
        r = C.build_report(runs, today)
        self.assertEqual(r.phase, "Taper")
        recs = " ".join(r.recommendations)
        self.assertIn("Taper", recs)
        self.assertNotIn("Build weekly volume", recs)  # don't build in taper


class TestNoData(unittest.TestCase):
    def test_no_efforts_gives_calibration_summary(self):
        today = date(2026, 7, 21)
        r = C.build_report([run("2026-07-14", 10)], today)  # no best_efforts
        self.assertIsNone(r.projection_seconds)
        self.assertIn("Not enough", r.summary)

    def test_no_data_does_not_fabricate_effort_basis(self):
        # Bug #2: must not claim the projection "leans on a 5K and stale half"
        # when there is no projection at all.
        r = C.build_report([run("2026-07-14", 10)], date(2026, 7, 21))
        recs = " ".join(r.recommendations)
        self.assertNotIn("tune-up", recs)
        self.assertNotIn("stale", recs)


class TestQAFixes(unittest.TestCase):
    def test_partial_current_week_excluded_from_avg(self):
        # Bug #1: 3 full 60-mi weeks + a partial current week must average ~60,
        # not be dragged down by the in-progress week.
        today = date(2026, 8, 25)   # Tue; current week starts Mon 08-24
        runs = []
        for wk_mon in ("2026-08-03", "2026-08-10", "2026-08-17"):
            runs += [run(wk_mon, 30), run(wk_mon, 30)]   # 60 mi full weeks
        runs.append(run("2026-08-24", 8))                # partial current week
        r = C.build_report(runs, today)
        self.assertAlmostEqual(r.avg_mpw, 60.0, places=1)
        self.assertNotIn("Build weekly volume", " ".join(r.recommendations))

    def test_past_race_is_complete(self):
        # Bug #3: after race day, don't stay in "Race week" / taper.
        r = C.build_report([run("2026-10-20", 8, [("5K", 1204)])],
                           date(2026, 11, 15))
        self.assertEqual(r.phase, "Race complete")
        self.assertIn("passed", r.summary)
        self.assertNotIn("Taper", " ".join(r.recommendations))

    def test_race_week_rec_not_two_week_taper(self):
        # Bug #4: race week gets its own advice, not "final 2 weeks".
        r = C.build_report([run("2026-10-25", 8, [("5K", 1204)])],
                           date(2026, 10, 30))   # 2 days out
        self.assertEqual(r.phase, "Race week")
        recs = " ".join(r.recommendations)
        self.assertIn("Race week", recs)
        self.assertNotIn("final 2 weeks", recs)


class TestRAG(unittest.TestCase):
    def test_no_projection_is_red(self):
        self.assertEqual(C._rag(None, 10), ("red", "Off target"))

    def test_baseline_thresholds_race_week(self):
        # weeks_to_race 0 -> no slack: green <=120, amber <=480, red beyond.
        self.assertEqual(C._rag(120, 0)[0], "green")
        self.assertEqual(C._rag(121, 0)[0], "amber")
        self.assertEqual(C._rag(480, 0)[0], "amber")
        self.assertEqual(C._rag(481, 0)[0], "red")

    def test_weeks_out_adds_slack(self):
        # 700s gap is red in race week but amber 16 weeks out (slack 240s).
        self.assertEqual(C._rag(700, 0)[0], "red")
        self.assertEqual(C._rag(700, 16)[0], "amber")

    def test_labels(self):
        self.assertEqual(C._rag(60, 2)[1], "On track")
        self.assertEqual(C._rag(300, 0)[1], "Closing the gap")   # amber
        self.assertEqual(C._rag(600, 0)[1], "Off target")

    def test_slack_clamped_beyond_16_weeks(self):
        self.assertEqual(C._rag(700, 40), C._rag(700, 16))       # clamp at 16

    def test_negative_gap_is_green(self):
        self.assertEqual(C._rag(-90, 0)[0], "green")             # ahead of goal

    def test_past_race_has_no_live_verdict(self):
        r = C.build_report([run("2026-10-20", 8, [("5K", 1204)])],
                           date(2026, 11, 15))
        self.assertEqual(r.rag, "none")
        self.assertEqual(r.rag_label, "Race complete")

    def test_build_report_sets_rag(self):
        runs = [run("2026-07-13", 16, [("5K", 1204)])]
        r = C.build_report(runs, date(2026, 7, 21))
        self.assertIn(r.rag, ("green", "amber", "red"))
        self.assertEqual((r.rag, r.rag_label), C._rag(r.gap_seconds, r.weeks_to_race))


if __name__ == "__main__":
    unittest.main()
