"""Thin Strava API client: OAuth token refresh + activity ingest.

Access tokens are short-lived (~6h). Strava may rotate the refresh token on
each refresh, so we always persist whatever it returns back to tokens.json.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Iterator

import requests

from .config import Config, TOKENS_PATH

TOKEN_URL = "https://www.strava.com/oauth/token"
API_BASE = "https://www.strava.com/api/v3"
# Refresh a little before actual expiry to avoid races on a token about to die.
EXPIRY_SKEW_SECONDS = 120
DEFAULT_TIMEOUT = 30


class StravaError(RuntimeError):
    """Raised when the Strava API returns an error we can't recover from."""


class TokenStore:
    """Persists the OAuth token triple (access, refresh, expiry) to disk."""

    def __init__(self, path: Path = TOKENS_PATH):
        self.path = path
        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.expires_at: int = 0
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (ValueError, OSError):
            # Corrupt/truncated tokens file (e.g. crash mid-write). Treat as
            # absent so we fall back to bootstrap / re-auth instead of crashing
            # on every subsequent run.
            return
        self.access_token = data.get("access_token")
        self.refresh_token = data.get("refresh_token")
        self.expires_at = int(data.get("expires_at", 0))

    def save(self, access_token: str, refresh_token: str, expires_at: int) -> None:
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.expires_at = int(expires_at)
        payload = json.dumps({
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_at": int(expires_at),
        }, indent=2)
        # Write to a temp file (created 0600 by mkstemp) then atomically rename,
        # so tokens are never world-readable and a crash mid-write can't corrupt
        # or lose the (rotated) refresh token.
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   prefix=".tokens-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(payload)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def is_access_valid(self, now: int) -> bool:
        return bool(self.access_token) and now < (self.expires_at - EXPIRY_SKEW_SECONDS)


class StravaClient:
    def __init__(self, config: Config | None = None,
                 store: TokenStore | None = None,
                 session: requests.Session | None = None):
        self.config = config or Config.from_env()
        self.store = store or TokenStore()
        self.session = session or requests.Session()
        # Seed the refresh token from env if we've never persisted one.
        if not self.store.refresh_token:
            self.store.refresh_token = self.config.bootstrap_refresh_token

    # -- auth ---------------------------------------------------------------

    def _now(self) -> int:
        return int(time.time())

    def _refresh_access_token(self) -> None:
        if not self.store.refresh_token:
            raise StravaError(
                "No refresh token available. Run `python -m src.authorize` once "
                "to complete the initial OAuth handshake."
            )
        try:
            resp = self.session.post(TOKEN_URL, data={
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": self.store.refresh_token,
            }, timeout=DEFAULT_TIMEOUT)
        except requests.RequestException as exc:
            raise StravaError(f"Network error during token refresh: {exc}") from exc
        if resp.status_code != 200:
            raise StravaError(
                f"Token refresh failed ({resp.status_code}): {resp.text}"
            )
        try:
            data = resp.json()
            self.store.save(
                access_token=data["access_token"],
                refresh_token=data["refresh_token"],
                expires_at=data["expires_at"],
            )
        except (ValueError, KeyError) as exc:
            raise StravaError(
                f"Unexpected token response from Strava: {exc}"
            ) from exc

    def _access_token(self) -> str:
        if not self.store.is_access_valid(self._now()):
            self._refresh_access_token()
        assert self.store.access_token  # narrowed by refresh above
        return self.store.access_token

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._access_token()}"}

    # -- activities ---------------------------------------------------------

    def iter_activities(self, after: int | None = None,
                        before: int | None = None,
                        per_page: int = 100) -> Iterator[dict[str, Any]]:
        """Yield summary activities, newest first, paging until exhausted.

        `after`/`before` are epoch seconds (Strava filters on start time).
        """
        page = 1
        while True:
            params: dict[str, Any] = {"per_page": per_page, "page": page}
            if after is not None:
                params["after"] = after
            if before is not None:
                params["before"] = before
            batch = self._get_activities_page(params)
            if not batch:
                return
            yield from batch
            if len(batch) < per_page:
                return
            page += 1

    def _get_activities_page(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Fetch one page, forcing a token refresh once on a 401."""
        url = f"{API_BASE}/athlete/activities"
        for attempt in range(2):
            try:
                resp = self.session.get(url, headers=self._auth_headers(),
                                        params=params, timeout=DEFAULT_TIMEOUT)
            except requests.RequestException as exc:
                raise StravaError(f"Network error fetching activities: {exc}") from exc
            if resp.status_code == 401 and attempt == 0:
                # Token rejected despite our clock; refresh once and retry.
                self._refresh_access_token()
                continue
            if resp.status_code == 429:
                raise StravaError("Rate limited by Strava (429). Try again later.")
            if resp.status_code != 200:
                raise StravaError(
                    f"Fetching activities failed ({resp.status_code}): {resp.text}"
                )
            try:
                return resp.json()
            except ValueError as exc:
                raise StravaError(f"Non-JSON activities response: {exc}") from exc
        # Unreachable: attempt 0 either returns, refreshes, or raises.
        raise StravaError("Failed to fetch activities after token refresh.")

    def get_activity(self, activity_id: int,
                     include_all_efforts: bool = True) -> dict[str, Any]:
        """Fetch one activity's detail (includes laps and best_efforts for runs)."""
        url = f"{API_BASE}/activities/{activity_id}"
        params = {"include_all_efforts": str(include_all_efforts).lower()}
        for attempt in range(2):
            try:
                resp = self.session.get(url, headers=self._auth_headers(),
                                        params=params, timeout=DEFAULT_TIMEOUT)
            except requests.RequestException as exc:
                raise StravaError(f"Network error fetching activity: {exc}") from exc
            if resp.status_code == 401 and attempt == 0:
                self._refresh_access_token()
                continue
            if resp.status_code == 429:
                raise StravaError("Rate limited by Strava (429). Try again later.")
            if resp.status_code != 200:
                raise StravaError(
                    f"Fetching activity {activity_id} failed "
                    f"({resp.status_code}): {resp.text}"
                )
            try:
                return resp.json()
            except ValueError as exc:
                raise StravaError(f"Non-JSON activity response: {exc}") from exc
        raise StravaError("Failed to fetch activity after token refresh.")

    def get_runs(self, after: int | None = None,
                 before: int | None = None) -> list[dict[str, Any]]:
        """All running activities in the window (Run + TrailRun)."""
        run_types = {"Run", "TrailRun"}
        return [a for a in self.iter_activities(after=after, before=before)
                if a.get("type") in run_types]
