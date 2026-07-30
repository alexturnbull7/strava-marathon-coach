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

### Status badge

The brief leads with a red/amber/green badge summarising how close the current
projection is to sub-3. It's derived from the projection gap with a
**weeks-adjusted buffer** — more slack far from race day, tightening to ~0 in
race week (green ≤ ~2 min + slack, amber ≤ ~8 min + slack, else red; no
projection or past race → no live verdict). The badge also carries a short
trajectory clause (e.g. "still closing — 4:23 faster over 8 wks" / "flat last
3 wks" / "holding") so a red/amber isn't deflating when you're still improving.

### Predicted race times

The brief shows a "Predicted race times" table — your projected 5K, 10K, half,
and marathon (the goal) from current fitness.

- **5K / 10K / half** are **HR-aware**: they come from your *threshold pace*,
  estimated from heart-rate-labelled tempo efforts (laps in ~86–93% of your max
  HR, run on fresh legs — fatigued/long-run laps are discounted). Threshold pace
  is treated as a ~1-hour race effort and extrapolated to each distance. This
  captures fitness that sub-maximal continuous segments miss (e.g. a real 5K far
  faster than any easy-run 5K split).
- **Marathon** stays effort-based (median Riegel from your longer efforts), so
  it doesn't over-predict from pure speed at your current volume.
- When there's no usable HR data, all distances fall back to the effort-based
  method.

`HRMAX` in `.env` optionally overrides the auto-detected max HR.

> Strava's own Performance Predictions are a mobile-only feature and are **not**
> exposed in the public API v3, so this is a transparent, HR-informed equivalent
> rather than Strava's ML numbers.

### Trend section

Near the top of the brief, a "Trend — are you improving?" section
(`src/trends.py`) shows an 8-week **retrospective** view — the marathon
projection recomputed as of each past week, so you can see the trajectory:

- **Trajectory** — how much the projection has improved over the window
- **Acute:chronic workload ratio** — flags an injury-risk volume spike (>1.5)
  or detraining (<0.8); shown only when triggered
- **Long-run progression** toward the 20mi target
- **Stagnation** — flags when the projection has plateaued

The projection trend renders as a static HTML bar sparkline (email-safe — Gmail
strips inline SVG, so no `<svg>` is used).

### Weekly volume

The HTML brief shows weekly volume (last 8 weeks) as an email-safe **area/line
chart** — the 8 points are interpolated into many thin, gapless HTML cells so
the silhouette reads as a filled line while still rendering in Gmail (which
strips SVG/canvas). The plain-text/markdown fallback keeps the weekly-volume
table.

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
