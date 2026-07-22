"""Tests for SMTP email delivery (no real network)."""
import os
import unittest
from unittest import mock

from src.notify import SmtpConfig, build_message, send_email


def cfg(**over):
    base = dict(host="smtp.example.com", port=465, user="me@example.com",
                password="pw", email_from="me@example.com",
                email_to="me@example.com")
    base.update(over)
    return SmtpConfig(**base)


class FakeServer:
    def __init__(self):
        self.logged_in = None
        self.sent = []
        self.quit_called = False

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, msg):
        self.sent.append(msg)

    def quit(self):
        self.quit_called = True


class TestConfig(unittest.TestCase):
    def test_use_ssl_by_port(self):
        self.assertTrue(cfg(port=465).use_ssl)
        self.assertFalse(cfg(port=587).use_ssl)

    def test_from_env_requires_core_fields(self):
        with mock.patch.dict(os.environ, {"SMTP_HOST": "", "SMTP_USER": "",
                                          "SMTP_PASSWORD": "", "EMAIL_TO": ""},
                             clear=True):
            with self.assertRaises(RuntimeError):
                SmtpConfig.from_env()

    def test_from_env_defaults_from_and_to_to_user(self):
        env = {"SMTP_HOST": "h", "SMTP_USER": "u@x.com",
               "SMTP_PASSWORD": "p", "SMTP_PORT": "465"}
        with mock.patch.dict(os.environ, env, clear=True):
            c = SmtpConfig.from_env()
            self.assertEqual(c.email_from, "u@x.com")
            self.assertEqual(c.email_to, "u@x.com")


class TestBuildMessage(unittest.TestCase):
    def test_headers_and_body(self):
        msg = build_message("Subj", "the brief body", cfg())
        self.assertEqual(msg["Subject"], "Subj")
        self.assertEqual(msg["From"], "me@example.com")
        self.assertEqual(msg["To"], "me@example.com")
        self.assertIn("the brief body", msg.get_content())


class TestSend(unittest.TestCase):
    def test_send_uses_injected_server(self):
        server = FakeServer()
        to = send_email("Subj", "body", cfg=cfg(), server=server)
        self.assertEqual(to, "me@example.com")
        self.assertEqual(server.logged_in, ("me@example.com", "pw"))
        self.assertEqual(len(server.sent), 1)
        self.assertEqual(server.sent[0]["Subject"], "Subj")
        # Injected servers are the caller's to close — we must not quit them.
        self.assertFalse(server.quit_called)


class TestMultipart(unittest.TestCase):
    def test_no_html_stays_single_part_plain(self):
        msg = build_message("S", "plain body", cfg())
        self.assertFalse(msg.is_multipart())
        self.assertEqual(msg.get_content_type(), "text/plain")
        self.assertIn("plain body", msg.get_content())

    def test_html_produces_multipart_alternative_plain_first(self):
        msg = build_message("S", "plain body", cfg(),
                            html="<html><body><p>hi</p></body></html>")
        self.assertTrue(msg.is_multipart())
        self.assertEqual(msg.get_content_type(), "multipart/alternative")
        parts = list(msg.iter_parts())
        self.assertEqual(len(parts), 2)
        # Plain must come first so non-HTML clients fall back correctly.
        self.assertEqual(parts[0].get_content_type(), "text/plain")
        self.assertEqual(parts[1].get_content_type(), "text/html")
        self.assertIn("plain body", parts[0].get_content())
        self.assertIn("<p>hi</p>", parts[1].get_content())

    def test_send_email_passes_html_through(self):
        server = FakeServer()
        send_email("S", "plain", cfg=cfg(), server=server,
                   html="<html><body>x</body></html>")
        sent = server.sent[0]
        self.assertTrue(sent.is_multipart())
        self.assertEqual(sent.get_content_type(), "multipart/alternative")
        # Ordering must hold on the send path too, not just build_message.
        parts = list(sent.iter_parts())
        self.assertEqual(parts[0].get_content_type(), "text/plain")
        self.assertEqual(parts[1].get_content_type(), "text/html")


if __name__ == "__main__":
    unittest.main()
