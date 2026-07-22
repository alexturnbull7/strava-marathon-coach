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
        # Real table structure: 2 tables, header + body cells present.
        self.assertEqual(self.html.count("<table"), 2)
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
