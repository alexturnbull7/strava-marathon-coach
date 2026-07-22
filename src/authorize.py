"""One-time OAuth bootstrap for Strava.

Run once:  python -m src.authorize

Opens the Strava consent page, catches the redirect on localhost, exchanges the
authorization code for tokens, and persists them to tokens.json. After this,
StravaClient refreshes automatically and you never need to run this again.

Prerequisite: in https://www.strava.com/settings/api set the app's
"Authorization Callback Domain" to `localhost`.
"""
from __future__ import annotations

import secrets
import sys
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

from .config import Config
from .strava_client import TOKEN_URL, TokenStore

REDIRECT_HOST = "localhost"
REDIRECT_PORT = 8721
REDIRECT_URI = f"http://{REDIRECT_HOST}:{REDIRECT_PORT}/callback"
# read_all so private activities are included; read gives volume/pace either way.
SCOPE = "activity:read_all"
AUTHORIZE_URL = "https://www.strava.com/oauth/authorize"


class _CallbackHandler(BaseHTTPRequestHandler):
    code: str | None = None
    error: str | None = None
    expected_state: str | None = None

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            # Ignore stray requests (favicon, probes) so the real redirect
            # still gets through.
            self.send_response(404)
            self.end_headers()
            return
        params = urllib.parse.parse_qs(parsed.query)
        got_state = params.get("state", [None])[0]
        if got_state != _CallbackHandler.expected_state:
            _CallbackHandler.error = "state_mismatch"
        else:
            _CallbackHandler.code = params.get("code", [None])[0]
            _CallbackHandler.error = params.get("error", [None])[0]
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        msg = ("Authorization complete. You can close this tab."
               if _CallbackHandler.code else
               f"Authorization failed: {_CallbackHandler.error}")
        self.wfile.write(f"<html><body><h3>{msg}</h3></body></html>".encode())

    def log_message(self, *args) -> None:  # silence per-request logging
        pass


def _build_authorize_url(client_id: str, state: str) -> str:
    query = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "approval_prompt": "auto",
        "scope": SCOPE,
        "state": state,
    })
    return f"{AUTHORIZE_URL}?{query}"


def main() -> int:
    config = Config.from_env()
    state = secrets.token_urlsafe(24)
    _CallbackHandler.expected_state = state
    url = _build_authorize_url(config.client_id, state)

    print(f"Opening browser for Strava authorization...\n  {url}\n")
    webbrowser.open(url)
    print(f"Waiting for the redirect on {REDIRECT_URI} ...")

    server = HTTPServer((REDIRECT_HOST, REDIRECT_PORT), _CallbackHandler)
    # Keep handling requests until the real /callback arrives — stray requests
    # (favicon, probes) hit the 404 branch and leave code/error unset.
    while _CallbackHandler.code is None and _CallbackHandler.error is None:
        server.handle_request()
    server.server_close()

    if _CallbackHandler.error:
        print(f"Authorization denied: {_CallbackHandler.error}", file=sys.stderr)
        return 1
    if not _CallbackHandler.code:
        print("No authorization code received.", file=sys.stderr)
        return 1

    resp = requests.post(TOKEN_URL, data={
        "client_id": config.client_id,
        "client_secret": config.client_secret,
        "code": _CallbackHandler.code,
        "grant_type": "authorization_code",
    }, timeout=30)
    if resp.status_code != 200:
        print(f"Token exchange failed ({resp.status_code}): {resp.text}",
              file=sys.stderr)
        return 1

    data = resp.json()
    TokenStore().save(
        access_token=data["access_token"],
        refresh_token=data["refresh_token"],
        expires_at=data["expires_at"],
    )
    athlete = data.get("athlete") or {}
    who = athlete.get("firstname", "athlete")
    print(f"\nSuccess — authorized as {who}. Tokens saved to tokens.json.")
    print("You can now run the ingest without re-authorizing.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
