"""Email delivery of the coaching brief via SMTP.

Config comes from .env (SMTP_HOST/PORT/USER/PASSWORD, EMAIL_FROM/TO). For Gmail,
use an app password and smtp.gmail.com:465. The send path accepts an injected
server object so it's testable without a real connection.
"""
from __future__ import annotations

import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    email_from: str
    email_to: str

    @property
    def use_ssl(self) -> bool:
        # 465 = implicit TLS (SMTP_SSL); anything else = STARTTLS.
        return self.port == 465

    @classmethod
    def from_env(cls) -> "SmtpConfig":
        host = os.environ.get("SMTP_HOST", "").strip()
        user = os.environ.get("SMTP_USER", "").strip()
        password = os.environ.get("SMTP_PASSWORD", "").strip()
        raw_port = os.environ.get("SMTP_PORT", "465").strip() or "465"
        try:
            port = int(raw_port)
        except ValueError:
            raise RuntimeError(
                f"SMTP_PORT must be a number, got {raw_port!r} (see .env.example)."
            )
        email_from = os.environ.get("EMAIL_FROM", "").strip() or user
        email_to = os.environ.get("EMAIL_TO", "").strip() or user
        missing = [k for k, v in (("SMTP_HOST", host), ("SMTP_USER", user),
                                  ("SMTP_PASSWORD", password),
                                  ("EMAIL_TO", email_to)) if not v]
        if missing:
            raise RuntimeError(
                "Email not configured — set " + ", ".join(missing) +
                " in .env (see .env.example)."
            )
        return cls(host=host, port=port, user=user, password=password,
                   email_from=email_from, email_to=email_to)


def build_message(subject: str, body: str, cfg: SmtpConfig,
                  html: str | None = None) -> EmailMessage:
    """Build the email. Pure and testable.

    `body` is the plain-text part. When `html` is given, an HTML alternative is
    attached, producing a `multipart/alternative` message with the plain part
    first and the HTML part second (so non-HTML clients fall back cleanly).
    When `html` is None the message stays a single `text/plain` part.
    """
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.email_from
    msg["To"] = cfg.email_to
    msg.set_content(body)
    if html is not None:
        msg.add_alternative(html, subtype="html")
    return msg


def send_email(subject: str, body: str,
               cfg: SmtpConfig | None = None,
               server: smtplib.SMTP | None = None,
               html: str | None = None) -> str:
    """Send the brief. Returns the recipient. Pass `server` to inject a fake.

    Pass `html` to send a multipart/alternative email; omit it for plain text.
    """
    cfg = cfg or SmtpConfig.from_env()
    msg = build_message(subject, body, cfg, html=html)

    own_server = server is None
    try:
        if own_server:
            # Construct inside the try so a failed starttls handshake can't leak
            # the socket. Both paths verify cert + hostname via the default ctx.
            if cfg.use_ssl:
                server = smtplib.SMTP_SSL(cfg.host, cfg.port,
                                          context=ssl.create_default_context())
            else:
                server = smtplib.SMTP(cfg.host, cfg.port)
                server.starttls(context=ssl.create_default_context())
        server.login(cfg.user, cfg.password)
        server.send_message(msg)
    finally:
        if own_server and server is not None:
            server.quit()
    return cfg.email_to
