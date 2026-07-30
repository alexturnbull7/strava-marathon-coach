"""Tests for the HTML brief renderer."""
import unittest
from datetime import date
from html import escape

from src import brief as B
from src import coach as C
from src import metrics as M


def run(d, mi, efforts=None):
    r = {"start_date_local": f"{d}T07:00:00Z", "distance": mi * M.METERS_PER_MILE}
    if efforts:
        r["best_efforts"] = [{"name": n, "elapsed_time": e, "moving_time": e}
                             for n, e in efforts]
    return r


class TestRenderHtml(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 7, 21)
        self.runs = [
            run("2026-07-06", 16),
            run("2026-07-13", 16, [("5K", 1204), ("10K", 2515)]),
        ]
        self.report = C.build_report(self.runs, self.today)
        self.html = B.render_html(self.runs, self.today, self.report)

    def test_is_html_document_with_tables(self):
        self.assertIn("<!doctype html", self.html.lower())
        self.assertIn("<table", self.html)

    def test_no_raw_markdown_pipes(self):
        # The whole point: tables are real <table>s, not markdown pipes.
        self.assertNotIn("|", self.html)
        self.assertNotIn("##", self.html)
        # Real table structure: predictions + volume (+ trend KPIs) as tables.
        self.assertGreaterEqual(self.html.count("<table"), 2)
        self.assertIn("<th", self.html)
        self.assertGreaterEqual(self.html.count("<td"), 8)

    def test_contains_key_values(self):
        # Summary appears (HTML-escaped — it contains an apostrophe).
        self.assertIn(escape(self.report.summary), self.html)
        # Projected finish time appears.
        self.assertIn(M.fmt_duration(self.report.projection_seconds), self.html)
        # A prediction effort and a weekly-volume week label appear.
        self.assertIn("5K", self.html)
        self.assertIn("Jul 13", self.html)

    def test_no_projection_shows_fallback(self):
        html = B.render_html([run("2026-07-13", 10)], self.today)  # no efforts
        self.assertIn("No qualifying best-effort data", html)

    def test_predicted_race_times_replaces_old_section(self):
        self.assertIn("Predicted race times", self.html)
        for d in ("5K", "10K", "Half-Marathon", "Marathon (goal)"):
            self.assertIn(d, self.html)
        self.assertIn("Based on", self.html)          # provenance note
        # Old per-effort→marathon section is gone.
        self.assertNotIn("Race predictions", self.html)
        self.assertNotIn("→ Marathon", self.html)
        md = B.render_markdown(self.runs, self.today, self.report)
        self.assertIn("## Predicted race times", md)
        self.assertIn("Marathon (goal)", md)

    def test_trend_section_present(self):
        self.assertIn("Trend — are you improving?", self.html)   # HTML header
        self.assertIn("Trajectory", self.html)                  # delta KPI, not a 2nd projection
        md = B.render_markdown(self.runs, self.today, self.report)
        self.assertIn("## Trend — are you improving?", md)        # markdown header
        self.assertIn("**Trajectory:**", md)
        # Sparkline must be email-safe (no inline SVG — Gmail strips it).
        self.assertNotIn("<svg", self.html)

    def test_weekly_volume_bar_graph_html_table_markdown(self):
        # HTML: a bar graph (email-safe, no SVG); markdown: still a table.
        self.assertIn("Miles per week", self.html)          # bar-chart caption
        self.assertIn("vertical-align:bottom", self.html)   # bar cells
        self.assertNotIn("<svg", self.html)
        md = B.render_markdown(self.runs, self.today, self.report)
        self.assertIn("## Weekly volume", md)
        self.assertIn("| Week | Miles | Runs | Long |", md)  # table retained
        self.assertNotIn(">Runs<", self.html)   # old HTML volume table is gone

    def test_rag_badge_present(self):
        # HTML pill (coloured, with the label) and a markdown status line.
        self.assertIn(self.report.rag_label, self.html)
        self.assertIn("border-radius:999px", self.html)   # the pill
        md = B.render_markdown(self.runs, self.today, self.report)
        self.assertIn(f"Status: {self.report.rag.upper()}", md)
        self.assertIn(self.report.rag_label, md)

    def test_trajectory_blurb_when_improving(self):
        today = date(2026, 8, 20)
        weeks = ["2026-07-06", "2026-07-13", "2026-07-20", "2026-07-27", "2026-08-03"]
        runs = [run(w, 30) for w in weeks]
        runs[0]["best_efforts"] = [{"name": "5K", "elapsed_time": 1300,
                                    "moving_time": 1300}]   # slower early
        runs[-1]["best_efforts"] = [{"name": "5K", "elapsed_time": 1150,
                                     "moving_time": 1150}]   # faster late
        html = B.render_html(runs, today)
        md = B.render_markdown(runs, today)
        self.assertIn("still closing", html)
        self.assertIn("still closing", md)
        self.assertIn("faster over", md)

    def test_no_trajectory_blurb_without_history(self):
        # setUp fixture has <2 retrospective projections -> no clause.
        md = B.render_markdown(self.runs, self.today, self.report)
        for out in (self.html, md):
            self.assertNotIn("still closing", out)
            self.assertNotIn("flat last 3 wks", out)

    def test_trajectory_flat_when_stagnating(self):
        today = date(2026, 8, 20)
        weeks = ["2026-07-06", "2026-07-13", "2026-07-20", "2026-07-27", "2026-08-03"]
        runs = [run(w, 30) for w in weeks]
        runs[0]["best_efforts"] = [{"name": "5K", "elapsed_time": 1200,
                                    "moving_time": 1200}]   # one effort -> flat
        self.assertIn("flat last 3 wks", B.render_html(runs, today))
        self.assertIn("flat last 3 wks", B.render_markdown(runs, today))

    def test_no_clause_when_past_race(self):
        # Past race -> rag "none" -> no pill/status line, so no clause even with
        # a real improving trend.
        today = date(2026, 11, 15)   # after Nov 1 race
        weeks = ["2026-10-05", "2026-10-12", "2026-10-19", "2026-10-26", "2026-11-02"]
        runs = [run(w, 30) for w in weeks]
        runs[0]["best_efforts"] = [{"name": "5K", "elapsed_time": 1300,
                                    "moving_time": 1300}]
        runs[-1]["best_efforts"] = [{"name": "5K", "elapsed_time": 1150,
                                     "moving_time": 1150}]
        html, md = B.render_html(runs, today), B.render_markdown(runs, today)
        self.assertNotIn("still closing", html)
        self.assertNotIn("still closing", md)
        self.assertNotIn("Status:", md)   # no status line post-race

    def test_weekly_volume_empty_state(self):
        html = B.render_html([], date(2026, 7, 21))
        self.assertIn("No runs logged yet", html)

    def test_area_chart_interpolates_and_email_safe(self):
        html = B._area_chart_html([10.0, 20.0, 15.0], ["a", "b", "c"], "cap")
        self.assertIn("cap", html)
        self.assertNotIn("<svg", html)
        self.assertIn(">a<", html)
        self.assertIn(">c<", html)
        # interpolation yields many more bar cells than the 3 input points
        self.assertGreater(html.count("vertical-align:bottom"), 3)
        self.assertIn("cap", B._area_chart_html([], [], "cap"))   # empty ok
        # single point and all-zeros must not crash
        self.assertIn(">x<", B._area_chart_html([15.0], ["x"], "cap"))
        self.assertIn("cap", B._area_chart_html([0.0, 0.0], ["a", "b"], "cap"))

    def test_bar_chart_helper_values_and_empty(self):
        html = B._bar_chart_html([(10.0, "Jul 06", "10"),
                                  (20.0, "Jul 13", "20")], "cap")
        self.assertIn("cap", html)
        self.assertIn(">10<", html)          # top value label
        self.assertIn(">Jul 13<", html)      # x label
        self.assertNotIn("<svg", html)
        # Empty input must not raise (div-by-zero guarded).
        self.assertIn("cap", B._bar_chart_html([], "cap"))

    def test_sparkline_renders_with_multi_week_history(self):
        # Efforts across weeks so ≥2 retrospective projections exist.
        today = date(2026, 8, 20)
        weeks = ["2026-07-06", "2026-07-13", "2026-07-20", "2026-07-27", "2026-08-03"]
        runs = [run(w, 30) for w in weeks]
        runs[0]["best_efforts"] = [{"name": "5K", "elapsed_time": 1300,
                                    "moving_time": 1300}]
        runs[-1]["best_efforts"] = [{"name": "5K", "elapsed_time": 1150,
                                     "moving_time": 1150}]
        html = B.render_html(runs, today)
        md = B.render_markdown(runs, today)
        self.assertIn("Gap to sub-3 by week", html)
        self.assertIn("Gap to sub-3 (min), by week", md)
        self.assertNotIn("<svg", html)

    def test_escapes_dynamic_text(self):
        # A recommendation containing a stray angle bracket must be escaped.
        report = C.build_report(self.runs, self.today)
        report.recommendations = ["taper < 2 weeks & rest"]
        html = B.render_html(self.runs, self.today, report)
        self.assertIn("taper &lt; 2 weeks &amp; rest", html)


class TestEmailRoundTrip(unittest.TestCase):
    """Build a real message from the actual brief output and inspect the parts."""

    def _cfg(self):
        from src.notify import SmtpConfig
        return SmtpConfig(host="h", port=465, user="u@x.com", password="p",
                          email_from="u@x.com", email_to="u@x.com")

    def test_real_brief_becomes_multipart_with_utf8_intact(self):
        from src.notify import build_message
        today = date(2026, 7, 21)
        runs = [run("2026-07-13", 16, [("5K", 1204)])]
        report = C.build_report(runs, today)
        md = B.render_markdown(runs, today, report)
        html = B.render_html(runs, today, report)

        msg = build_message("subj", md, self._cfg(), html=html)
        parts = list(msg.iter_parts())
        self.assertEqual(parts[0].get_content_type(), "text/plain")
        self.assertEqual(parts[1].get_content_type(), "text/html")
        # The plain part is the real markdown; the html part is the real HTML.
        self.assertIn("# Sub-3 Marathon Brief", parts[0].get_content())
        self.assertIn("<table", parts[1].get_content())
        # UTF-8 (em dash) survives in both parts — the launchd-locale risk.
        self.assertIn("—", parts[0].get_content())
        self.assertIn("—", parts[1].get_content())
        # Serializing to bytes must not raise (no locale-dependent encode).
        self.assertTrue(msg.as_bytes())


if __name__ == "__main__":
    unittest.main()
