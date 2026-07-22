"""Logic tests for StravaClient using a fake HTTP session (no live API)."""
import json
import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import requests

from src.config import Config
from src.strava_client import StravaClient, StravaError, TokenStore


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


class FakeSession:
    """Scripts .post (token) and .get (activities) responses."""

    def __init__(self, token_resp, get_responses):
        self._token_resp = token_resp
        self._get_responses = list(get_responses)
        self.post_calls = []
        self.get_calls = []

    def post(self, url, data=None, timeout=None):
        self.post_calls.append(data)
        return self._token_resp

    def get(self, url, headers=None, params=None, timeout=None):
        self.get_calls.append(params)
        return self._get_responses.pop(0)


def make_config():
    return Config(client_id="cid", client_secret="secret",
                  bootstrap_refresh_token="seed-refresh")


def make_client(tmp, token_resp, get_responses):
    store = TokenStore(path=Path(tmp) / "tokens.json")
    session = FakeSession(token_resp, get_responses)
    return StravaClient(config=make_config(), store=store, session=session), session, store


class TestTokenRefresh(unittest.TestCase):
    def test_refreshes_and_persists_rotated_token(self):
        with TemporaryDirectory() as tmp:
            token_resp = FakeResponse(200, {
                "access_token": "new-access",
                "refresh_token": "rotated-refresh",  # Strava rotated it
                "expires_at": 9999999999,
            })
            client, session, store = make_client(tmp, token_resp, [FakeResponse(200, [])])
            list(client.iter_activities())
            # One refresh happened, seeded from env refresh token.
            self.assertEqual(len(session.post_calls), 1)
            self.assertEqual(session.post_calls[0]["refresh_token"], "seed-refresh")
            # Rotated token was persisted to disk.
            saved = json.loads((Path(tmp) / "tokens.json").read_text())
            self.assertEqual(saved["refresh_token"], "rotated-refresh")
            self.assertEqual(store.access_token, "new-access")

    def test_valid_token_is_not_refreshed(self):
        with TemporaryDirectory() as tmp:
            store = TokenStore(path=Path(tmp) / "tokens.json")
            store.save("live-access", "r", 9999999999)  # far-future expiry
            session = FakeSession(FakeResponse(200, {}), [FakeResponse(200, [])])
            client = StravaClient(config=make_config(), store=store, session=session)
            list(client.iter_activities())
            self.assertEqual(len(session.post_calls), 0)  # no refresh needed

    def test_no_refresh_token_raises(self):
        with TemporaryDirectory() as tmp:
            store = TokenStore(path=Path(tmp) / "tokens.json")
            cfg = Config(client_id="c", client_secret="s", bootstrap_refresh_token=None)
            client = StravaClient(config=cfg, store=store,
                                  session=FakeSession(FakeResponse(200, {}), []))
            with self.assertRaises(StravaError):
                list(client.iter_activities())


class TestPaginationAndFiltering(unittest.TestCase):
    def _token(self):
        return FakeResponse(200, {"access_token": "a", "refresh_token": "r",
                                  "expires_at": 9999999999})

    def test_pagination_stops_on_short_page(self):
        with TemporaryDirectory() as tmp:
            # per_page defaults to 100; a 2-item page ends pagination.
            page1 = FakeResponse(200, [{"type": "Run"}, {"type": "Ride"}])
            client, session, _ = make_client(tmp, self._token(), [page1])
            acts = list(client.iter_activities())
            self.assertEqual(len(acts), 2)
            self.assertEqual(len(session.get_calls), 1)  # didn't ask for page 2

    def test_full_page_then_empty(self):
        with TemporaryDirectory() as tmp:
            full = FakeResponse(200, [{"type": "Run"}] * 100)
            empty = FakeResponse(200, [])
            client, session, _ = make_client(tmp, self._token(), [full, empty])
            acts = list(client.iter_activities())
            self.assertEqual(len(acts), 100)
            self.assertEqual(len(session.get_calls), 2)

    def test_get_runs_filters_to_running_types(self):
        with TemporaryDirectory() as tmp:
            page = FakeResponse(200, [
                {"type": "Run", "id": 1}, {"type": "Ride", "id": 2},
                {"type": "TrailRun", "id": 3}, {"type": "Swim", "id": 4},
            ])
            client, _, _ = make_client(tmp, self._token(), [page])
            runs = client.get_runs()
            self.assertEqual({r["id"] for r in runs}, {1, 3})

    def test_rate_limit_raises(self):
        with TemporaryDirectory() as tmp:
            client, _, _ = make_client(tmp, self._token(), [FakeResponse(429, {})])
            with self.assertRaises(StravaError):
                list(client.iter_activities())

    def test_401_triggers_refresh_and_retry(self):
        with TemporaryDirectory() as tmp:
            store = TokenStore(path=Path(tmp) / "tokens.json")
            store.save("stale-but-unexpired", "r", 9999999999)
            token_resp = FakeResponse(200, {"access_token": "fresh",
                                            "refresh_token": "r2",
                                            "expires_at": 9999999999})
            session = FakeSession(token_resp, [
                FakeResponse(401, {}),                    # first call rejected
                FakeResponse(200, [{"type": "Run"}]),     # succeeds after refresh
            ])
            client = StravaClient(config=make_config(), store=store, session=session)
            acts = list(client.iter_activities())
            self.assertEqual(len(acts), 1)
            self.assertEqual(len(session.post_calls), 1)   # exactly one refresh
            self.assertEqual(len(session.get_calls), 2)    # original + retry


class TestRobustness(unittest.TestCase):
    def test_corrupt_tokens_file_does_not_crash(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tokens.json"
            path.write_text("{ this is not json")
            store = TokenStore(path=path)  # must not raise
            self.assertIsNone(store.access_token)

    def test_saved_tokens_file_is_owner_only(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tokens.json"
            TokenStore(path=path).save("a", "r", 123)
            mode = stat.S_IMODE(os.stat(path).st_mode)
            self.assertEqual(mode, 0o600)

    def test_network_error_becomes_strava_error(self):
        class BoomSession:
            def get(self, *a, **k):
                raise requests.ConnectionError("dns fail")
            def post(self, *a, **k):
                raise requests.ConnectionError("dns fail")
        with TemporaryDirectory() as tmp:
            store = TokenStore(path=Path(tmp) / "tokens.json")
            store.save("valid", "r", 9999999999)
            client = StravaClient(config=make_config(), store=store,
                                  session=BoomSession())
            with self.assertRaises(StravaError):
                list(client.iter_activities())

    def test_malformed_token_response_raises_strava_error(self):
        with TemporaryDirectory() as tmp:
            store = TokenStore(path=Path(tmp) / "tokens.json")  # no valid token
            bad_token = FakeResponse(200, {"nope": 1})  # missing required keys
            session = FakeSession(bad_token, [])
            client = StravaClient(config=make_config(), store=store, session=session)
            with self.assertRaises(StravaError):
                list(client.iter_activities())


if __name__ == "__main__":
    unittest.main()
