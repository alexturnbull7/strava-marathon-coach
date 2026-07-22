"""Configuration loaded from environment / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Project root = parent of this file's directory (src/).
ROOT = Path(__file__).resolve().parent.parent
TOKENS_PATH = ROOT / "tokens.json"

load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Config:
    client_id: str
    client_secret: str
    # Only used to bootstrap the very first token exchange if tokens.json is absent.
    bootstrap_refresh_token: str | None = None

    @classmethod
    def from_env(cls) -> "Config":
        client_id = os.environ.get("STRAVA_CLIENT_ID", "").strip()
        client_secret = os.environ.get("STRAVA_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            raise RuntimeError(
                "STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET must be set. "
                "Copy .env.example to .env and fill them in from "
                "https://www.strava.com/settings/api"
            )
        refresh = os.environ.get("STRAVA_REFRESH_TOKEN", "").strip() or None
        return cls(client_id=client_id, client_secret=client_secret,
                   bootstrap_refresh_token=refresh)
