# Strava Marathon Coach

Reads your runs from Strava and tells you whether you're on track for a
**sub-3:00 NYC Marathon (Nov 1, 2026)** — i.e. holding 6:52/mi (4:16/km) for 26.2.

Built slice by slice with an agentic build → QA → verify loop.

## Status

- [x] **Ingest** — OAuth + fetch runs/laps/best-efforts (`src/strava_client.py`, `src/ingest.py`)
- [x] **Analysis** — volume, rest-stripped rep paces, Riegel race prediction (`src/metrics.py`, `src/analyze.py`)
- [x] **Coach** — prioritized verdict vs the sub-3 goal (`src/coach.py`)
- [x] **Delivery** — markdown brief emailed daily at noon (`src/brief.py`, `src/notify.py`, launchd)

## One-time setup

1. **Register a Strava API app** at <https://www.strava.com/settings/api>
   - Set **Authorization Callback Domain** to `localhost`
   - Note your **Client ID** and **Client Secret**
2. **Configure**
   ```bash
   cp .env.example .env
   # edit .env: paste STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET
   ```
3. **Install**
   ```bash
   python3 -m venv .venv
   ./.venv/bin/pip install -r requirements.txt
   ```
4. **Authorize once** (opens your browser, saves tokens to `tokens.json`)
   ```bash
   ./.venv/bin/python -m src.authorize
   ```

## Usage

```bash
./.venv/bin/python -m src.ingest  --days 30    # raw runs + mileage
./.venv/bin/python -m src.analyze --days 90    # full analysis dump
./.venv/bin/python -m src.brief --stdout       # the coaching brief (markdown)
./.venv/bin/python -m src.brief --email        # write report + email it
```

After the one-time authorization, tokens refresh automatically — no re-auth.

The emailed brief is a `multipart/alternative` message: a formatted **HTML**
version (real tables, branded styling) with the plain-text markdown as a
fallback for clients that don't render HTML. No extra configuration needed.

## Daily email at noon (launchd)

1. **Add email creds to `.env`** (see `.env.example`). For Gmail, create an
   [App Password](https://myaccount.google.com/apppasswords) and set
   `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_TO`.
2. **Test delivery once:** `./.venv/bin/python -m src.brief --email`
3. **Install the schedule:**
   ```bash
   bash launchd/install.sh
   ```
   Generates the launchd plist for this checkout, loads it, and runs
   `brief --email` at 12:00 local daily. Logs to `logs/daily.log`.
   To stop: `launchctl unload ~/Library/LaunchAgents/com.stravamarathoncoach.daily.plist`

## Tests

```bash
./.venv/bin/python -m unittest discover tests
```

## Notes

- `tokens.json`, `.env`, and `data/` hold secrets / personal data and are
  gitignored. Tokens are written atomically with `0600` permissions.
- Scopes requested: `activity:read_all` (includes private activities).
