"""Unit tests for pure analysis functions."""
import statistics
import unittest
from datetime import date

from src import metrics as M


class TestFormatting(unittest.TestCase):
    def test_fmt_pace(self):
        self.assertEqual(M.fmt_pace(347.3), "5:47/mi")
        self.assertEqual(M.fmt_pace(0), "-")

    def test_fmt_duration(self):
        self.assertEqual(M.fmt_duration(10800), "3:00:00")
        self.assertEqual(M.fmt_duration(12931), "3:35:31")
        self.assertEqual(M.fmt_duration(347), "5:47")

    def test_sub3_pace_is_652(self):
        self.assertEqual(M.fmt_pace(M.SUB3_PACE_PER_MILE), "6:52/mi")

    def test_pace_per_mile_guards(self):
        self.assertEqual(M.pace_per_mile(0, 100), 0.0)
        self.assertEqual(M.pace_per_mile(1609.344, 0), 0.0)
        self.assertAlmostEqual(M.pace_per_mile(1609.344, 360), 360, places=1)


class TestRiegel(unittest.TestCase):
    def test_riegel_5k_to_marathon(self):
        secs = M.riegel(1348, 5000, M.MARATHON_M)
        self.assertTrue(3 * 3600 + 30 * 60 < secs < 3 * 3600 + 40 * 60,
                        f"got {M.fmt_duration(secs)}")

    def test_riegel_monotonic_in_time(self):
        self.assertLess(M.riegel(1200, 5000, M.MARATHON_M),
                        M.riegel(1400, 5000, M.MARATHON_M))


class TestWeeklyVolume(unittest.TestCase):
    def _run(self, d, mi):
        return {"start_date_local": f"{d}T07:00:00Z",
                "distance": mi * M.METERS_PER_MILE}

    def test_groups_by_week_and_tracks_long_run(self):
        runs = [
            self._run("2026-07-06", 6),   # Mon
            self._run("2026-07-08", 10),  # Wed same week
            self._run("2026-07-13", 5),   # next Mon
            self._run("2026-07-19", 16),  # Sun of the 2026-07-13 week
        ]
        weeks = M.weekly_volume(runs)
        self.assertEqual(len(weeks), 2)
        self.assertEqual(weeks[0].week_start, date(2026, 7, 6))
        self.assertAlmostEqual(weeks[0].miles, 16, places=3)
        self.assertEqual(weeks[0].runs, 2)
        self.assertAlmostEqual(weeks[0].long_run_miles, 10, places=3)
        self.assertAlmostEqual(weeks[1].miles, 21, places=3)
        self.assertAlmostEqual(weeks[1].long_run_miles, 16, places=3)

    def test_ignores_undated_runs(self):
        weeks = M.weekly_volume([{"distance": 1000}])
        self.assertEqual(weeks, [])

    def test_gap_fills_zero_mileage_weeks(self):
        # Two runs three weeks apart -> the two empty middle weeks appear as 0.
        runs = [self._run("2026-06-01", 10),   # Mon
                self._run("2026-06-22", 12)]    # 3 weeks later
        weeks = M.weekly_volume(runs)
        self.assertEqual(len(weeks), 4)
        self.assertAlmostEqual(weeks[1].miles, 0.0)
        self.assertEqual(weeks[1].runs, 0)
        self.assertAlmostEqual(weeks[2].miles, 0.0)


class TestClassifyWorkout(unittest.TestCase):
    def _lap(self, dist_m, secs):
        return {"distance": dist_m, "moving_time": secs}

    def test_real_5x1k_reps_detected_rest_stripped(self):
        # Actual laps from the 2026-07-17 "5 x 1k (90 seconds)" session.
        laps = [
            self._lap(1000, 309),  # warmup
            self._lap(1000, 294),  # warmup
            self._lap(1000, 296),  # warmup
            self._lap(1000, 218),  # rep
            self._lap(129, 90),    # recovery
            self._lap(1000, 216),  # rep
            self._lap(97, 90),     # recovery
            self._lap(1000, 216),  # rep
            self._lap(113, 90),    # recovery
            self._lap(1000, 214),  # rep
            self._lap(80, 90),     # recovery
            self._lap(1000, 215),  # rep
            self._lap(1000, 325),  # cooldown
            self._lap(933, 300),   # cooldown
        ]
        wb = M.classify_workout(laps)
        self.assertTrue(wb.is_intervals)
        self.assertEqual(wb.rep_count, 5)
        # True rep pace ~5:47/mi (vs ~7:40 summary average).
        self.assertTrue(340 <= wb.work_pace_per_mile <= 355,
                        f"got {M.fmt_pace(wb.work_pace_per_mile)}")

    def test_steady_run_with_variance_is_not_intervals(self):
        # Realistic mile splits with normal variance + a short final lap —
        # this is what previously got mislabeled "reps".
        laps = [self._lap(1609, t) for t in (470, 480, 465, 490, 475, 482)]
        laps.append(self._lap(200, 60))  # short finishing partial
        self.assertFalse(M.classify_workout(laps).is_intervals)

    def test_race_km_splits_not_intervals(self):
        # A half marathon auto-lapped per km: all fast, contiguous, no recovery.
        laps = [self._lap(1000, t) for t in
                (300, 298, 302, 305, 299, 297, 301, 300, 296, 303)]
        laps.append(self._lap(150, 44))  # partial final km
        self.assertFalse(M.classify_workout(laps).is_intervals)

    def test_continuous_tempo_block_is_not_intervals(self):
        # Warmup, then 4 contiguous fast km (no recovery between), then cooldown.
        laps = ([self._lap(1000, 480), self._lap(1000, 470)]        # warmup
                + [self._lap(1000, 240) for _ in range(4)]          # tempo block
                + [self._lap(1000, 485)])                           # cooldown
        self.assertFalse(M.classify_workout(laps).is_intervals)

    def test_too_few_laps(self):
        self.assertFalse(M.classify_workout([self._lap(1000, 200)]).is_intervals)


class TestBestEfforts(unittest.TestCase):
    def _run(self, name, d, efforts):
        # efforts: (name, elapsed, moving) tuples.
        return {"name": name, "start_date_local": f"{d}T07:00:00Z",
                "best_efforts": [{"name": n, "elapsed_time": e, "moving_time": m}
                                 for n, e, m in efforts]}

    def test_picks_fastest_across_runs_and_ignores_unknown(self):
        runs = [
            self._run("Tempo A", "2026-07-01", [("5K", 1400, 1400),
                                                ("Sprint", 10, 10)]),
            self._run("Tempo B", "2026-07-10", [("5K", 1348, 1348),
                                                ("10K", 3148, 3148)]),
        ]
        best = M.best_efforts(runs)
        self.assertEqual(set(best), {"5K", "10K"})   # "Sprint" not a target
        self.assertEqual(best["5K"].seconds, 1348)   # fastest wins
        self.assertEqual(best["5K"].source, "Tempo B")

    def test_uses_elapsed_not_moving_time(self):
        # elapsed > moving (a mid-effort pause) — must use elapsed.
        runs = [self._run("x", "2026-07-01", [("5K", 1360, 1348)])]
        self.assertEqual(M.best_efforts(runs)["5K"].seconds, 1360)

    def test_predictions_sorted_longest_first(self):
        best = M.best_efforts([
            self._run("x", "2026-07-01",
                      [("5K", 1348, 1348), ("Half-Marathon", 6300, 6300)]),
        ])
        preds = M.marathon_predictions(best)
        self.assertEqual(preds[0].from_effort.distance_name, "Half-Marathon")


class TestPredictionSummary(unittest.TestCase):
    def _effort(self, name, dist_m, secs, d):
        return M.Effort(distance_name=name, distance_m=dist_m, seconds=secs,
                        source_date=date.fromisoformat(d))

    def _preds(self, *efforts):
        return M.marathon_predictions({e.distance_name: e for e in efforts})

    def test_median_resists_stale_outlier(self):
        # One stale, soft half projecting way slow shouldn't dominate.
        preds = self._preds(
            self._effort("Half-Marathon", 21097.5, 6300, "2026-04-25"),  # ~3:38
            self._effort("10K", 10000, 2515, "2026-05-03"),              # ~3:12
            self._effort("5K", 5000, 1204, "2026-06-06"),                # ~3:12
        )
        # No recency filter: median of the three, not the slow outlier.
        s = M.summarize_prediction(preds, today=None)
        self.assertFalse(s.used_recent_only)
        self.assertLess(s.median_seconds, 3 * 3600 + 20 * 60)

    def test_recency_filter_prefers_recent_efforts(self):
        preds = self._preds(
            self._effort("Half-Marathon", 21097.5, 6300, "2026-04-25"),  # stale
            self._effort("5K", 5000, 1204, "2026-06-06"),                # recent
        )
        s = M.summarize_prediction(preds, today=date(2026, 7, 21),
                                   recent_days=56)
        self.assertTrue(s.used_recent_only)
        self.assertEqual(s.n_efforts, 1)      # only the 5K is within 8 weeks

    def test_falls_back_to_all_when_none_recent(self):
        preds = self._preds(
            self._effort("5K", 5000, 1204, "2026-01-01"),   # all stale
        )
        s = M.summarize_prediction(preds, today=date(2026, 7, 21))
        self.assertFalse(s.used_recent_only)
        self.assertEqual(s.n_efforts, 1)

    def test_empty(self):
        self.assertIsNone(M.summarize_prediction([]))


class TestPredictRaceTimes(unittest.TestCase):
    def _run(self, d, efforts):
        return {"start_date_local": f"{d}T07:00:00Z",
                "best_efforts": [{"name": n, "elapsed_time": e, "moving_time": e}
                                 for n, e in efforts]}

    def test_predicts_all_four_distances_increasing(self):
        runs = [self._run("2026-07-13", [("5K", 1200), ("10K", 2500)])]
        rt = M.predict_race_times(runs, date(2026, 7, 21))
        self.assertTrue(rt)
        names = [p.distance_name for p in rt.predictions]
        self.assertEqual(names, ["5K", "10K", "Half-Marathon", "Marathon"])
        secs = [p.seconds for p in rt.predictions]
        self.assertEqual(secs, sorted(secs))                 # longer = slower
        self.assertGreater(rt.predictions[-1].seconds,
                           rt.predictions[0].seconds * 8)    # marathon >> 5K

    def test_marathon_is_median_of_riegel_projections(self):
        efforts = [("5K", 1200), ("10K", 2500), ("Half-Marathon", 5600)]
        runs = [self._run("2026-07-13", efforts)]
        rt = M.predict_race_times(runs, date(2026, 7, 21))
        marathon = next(p for p in rt.predictions if p.distance_name == "Marathon")
        expected = statistics.median([
            M.riegel(s, dict(zip(["5K", "10K", "Half-Marathon"],
                                 [5000.0, 10000.0, 21097.5]))[n], M.MARATHON_M)
            for n, s in efforts])
        self.assertAlmostEqual(marathon.seconds, expected, places=3)

    def test_recency_flag_and_fallback(self):
        recent = [self._run("2026-07-13", [("5K", 1200)])]
        self.assertTrue(M.predict_race_times(recent, date(2026, 7, 21))
                        .used_recent_only)
        stale = [self._run("2026-01-01", [("5K", 1200)])]
        rt = M.predict_race_times(stale, date(2026, 7, 21))
        self.assertFalse(rt.used_recent_only)   # fell back to all efforts
        self.assertTrue(rt)                      # still predicts

    def test_no_efforts_is_empty(self):
        rt = M.predict_race_times([{"start_date_local": "2026-07-13T07:00:00Z",
                                    "distance": 10000}], date(2026, 7, 21))
        self.assertFalse(rt)
        self.assertEqual(rt.predictions, [])

    def test_marathon_row_matches_header_projection(self):
        # The predicted-Marathon row must equal the coach's header projection —
        # both are median-of-Riegel over the same recent efforts.
        from src import coach as C
        runs = [self._run("2026-07-13", [("5K", 1200), ("10K", 2500)])]
        today = date(2026, 7, 21)
        marathon = next(p for p in M.predict_race_times(runs, today).predictions
                        if p.distance_name == "Marathon")
        report = C.build_report(runs, today)
        self.assertAlmostEqual(marathon.seconds, report.projection_seconds, 3)

    def test_never_slower_than_actual_same_distance_effort(self):
        # Strong 5K + weak mile: predicted 5K must not read slower than the
        # actual 5K (floored), despite the pessimistic mile->5K projection.
        runs = [self._run("2026-07-13", [("1 mile", 420), ("5K", 1200)])]
        five_k = next(p for p in M.predict_race_times(runs, date(2026, 7, 21))
                      .predictions if p.distance_name == "5K")
        self.assertLessEqual(five_k.seconds, 1200)


class TestHRModel(unittest.TestCase):
    def _hr_run(self, d, laps, efforts=None, maxhr=186, total=None):
        r = {"start_date_local": f"{d}T07:00:00Z", "max_heartrate": maxhr,
             "distance": total if total is not None else sum(l[0] for l in laps),
             "laps": [{"distance": dd, "moving_time": tt, "average_heartrate": hr}
                      for dd, tt, hr in laps]}
        if efforts:
            r["best_efforts"] = [{"name": n, "elapsed_time": e, "moving_time": e}
                                 for n, e in efforts]
        return r

    def test_hrmax_observed_and_override(self):
        runs = [{"max_heartrate": 180}, {"max_heartrate": 186}]
        self.assertEqual(M.estimate_hrmax(runs), 186)
        self.assertEqual(M.estimate_hrmax(runs, override=190), 190)
        self.assertIsNone(M.estimate_hrmax([{"distance": 1000}]))

    def test_threshold_from_fresh_hr_laps(self):
        run = self._hr_run("2026-07-14", [(1000, 240, 165)] * 4)  # 4:00/km @165
        thr = M.estimate_threshold_pace([run], M.estimate_hrmax([run]))
        self.assertIsNotNone(thr)
        self.assertAlmostEqual(thr.pace_per_km_s, 240, delta=1)

    def test_long_run_laps_excluded(self):
        run = self._hr_run("2026-07-14", [(1000, 240, 165)] * 4, total=25000)
        self.assertIsNone(M.estimate_threshold_pace([run], 186))   # fatigue

    def test_deep_laps_excluded(self):
        # 9km of easy running, then threshold reps — the reps are on tired legs.
        run = self._hr_run("2026-07-14",
                           [(9000, 2700, 140)] + [(1000, 240, 165)] * 4)
        self.assertIsNone(M.estimate_threshold_pace([run], 186))

    def test_no_hr_returns_none(self):
        self.assertIsNone(M.estimate_threshold_pace(
            [{"start_date_local": "2026-07-14T07:00:00Z", "distance": 5000}], None))

    def test_threshold_race_prediction_5k(self):
        thr = M.ThresholdEstimate(pace_per_km_s=240, n_laps=5)  # 4:00/km threshold
        secs = M.threshold_race_prediction(thr, 5000.0)
        self.assertTrue(18 * 60 <= secs <= 20 * 60, secs)   # ~19:00

    def test_predict_uses_hr_for_short_marathon_effort_based(self):
        run = self._hr_run("2026-07-14", [(1000, 240, 165)] * 5,
                           efforts=[("5K", 1300), ("10K", 2700)])
        rt = M.predict_race_times([run], date(2026, 7, 21))
        by = {p.distance_name: p for p in rt.predictions}
        self.assertTrue(by["5K"].hr_based and by["10K"].hr_based
                        and by["Half-Marathon"].hr_based)
        self.assertFalse(by["Marathon"].hr_based)      # marathon stays effort-based
        self.assertTrue(rt.has_hr_based)
        # HR-based 5K (~19:00) beats the conservative effort-based 5K (21:40).
        self.assertLess(by["5K"].seconds, 1300)

    def test_hrmax_drops_spike_and_garbage(self):
        spike = [{"max_heartrate": h} for h in (184, 185, 186, 210)]
        self.assertEqual(M.estimate_hrmax(spike), 186)          # 210 = spike
        self.assertEqual(M.estimate_hrmax(
            [{"max_heartrate": 300}, {"max_heartrate": 180}]), 180)  # 300 garbage
        self.assertEqual(M.estimate_hrmax(
            [{"max_heartrate": 186}, {"max_heartrate": 184}]), 186)  # legit kept

    def test_none_hr_lap_excluded(self):
        laps = [{"distance": 1000, "moving_time": 240, "average_heartrate": None}
                for _ in range(4)]
        run = {"start_date_local": "2026-07-14T07:00:00Z", "max_heartrate": 186,
               "distance": 4000, "laps": laps}
        self.assertIsNone(M.estimate_threshold_pace([run], 186))

    def test_fresh_boundary_at_8km_included(self):
        # 6km easy (out of band), then 3 reps whose starts are 6000/7000/8000m.
        # The 8000m rep is included (strict >), so all 3 qualify; a flip to >=
        # would drop it to 2 and return None — pinning the boundary.
        run = self._hr_run("2026-07-14", [(6000, 1800, 140)] + [(1000, 240, 165)] * 3)
        self.assertIsNotNone(M.estimate_threshold_pace([run], 186))

    def test_threshold_without_efforts_predicts_short_only(self):
        run = self._hr_run("2026-07-14", [(1000, 240, 165)] * 5)  # HR laps, no efforts
        rt = M.predict_race_times([run], date(2026, 7, 21))
        names = [p.distance_name for p in rt.predictions]
        self.assertIn("5K", names)
        self.assertNotIn("Marathon", names)   # no effort source for marathon
        self.assertTrue(rt.has_hr_based)

    def test_unreliable_threshold_falls_back_to_effort(self):
        # Pathologically slow "threshold" (7:00/km) + a fast 5K effort: the HR
        # predictions would exceed the effort marathon, so reject the threshold.
        run = self._hr_run("2026-07-14", [(1000, 420, 165)] * 5, efforts=[("5K", 900)])
        rt = M.predict_race_times([run], date(2026, 7, 21))
        self.assertFalse(rt.has_hr_based)


if __name__ == "__main__":
    unittest.main()
