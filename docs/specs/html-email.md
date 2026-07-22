# Spec: HTML coaching-brief email

- **Status:** shipped (2026-07-22)
- **Epic:** [#5 epic: HTML email brief](https://github.com/alexturnbull7/strava-marathon-coach/issues/5) (closed)
- **Created:** 2026-07-22

## Goal

Deliver the daily coaching brief as a `multipart/alternative` email that renders
as formatted HTML (real tables, bold, headings) with a graceful plain-text
fallback.

## Background

`src/brief.py` builds a markdown brief and `src/notify.py` sends it as a single
`text/plain` part (`set_content`). In mail clients the markdown tables render as
raw `| … |` pipes, so the most useful parts (race predictions, weekly volume)
are hard to read — especially on mobile. Nothing in the stack produces HTML
today.

## Requirements

1. When `--email` runs, the message is `multipart/alternative` with a
   `text/plain` part (the existing markdown) ordered first and a `text/html`
   part second.
2. `send_email(subject, body, html=None, …)` is backward-compatible: with
   `html=None` the output is the current single-part plain-text email and
   existing tests pass unchanged.
3. A new `render_html(runs, today, report)` builds HTML directly from the
   `CoachReport`/runs data (no markdown parsing), containing the summary line,
   Priorities list, Race-predictions table, and Weekly-volume table.
4. HTML is email-client-safe: all CSS inline, table-based layout, no external
   assets/scripts/fonts; real `<table>` elements (no raw `|` pipes).
5. Branded light theme: amber→coral accent consistent with the app icon; no
   dark-mode media query.
6. Subject line (`email_subject`) is unchanged.
7. HTML generation is UTF-8/ASCII-locale safe (consistent with the launchd
   write fix).

## Out of scope

- Third-party deps (`markdown`, `premailer`, `jinja2`) or a generic
  markdown→HTML parser.
- Dark-mode theming.
- HTML for the saved `reports/<date>.md` file — it stays markdown.
- Attachments, embedded images, preheader tricks.

## Decisions (from the spec interview)

- **HTML source:** built directly from `CoachReport` (not by converting the
  markdown) — exact control, no parser to maintain.
- **Style:** branded light theme, light-only (dark mode is unreliable across
  mail clients).
- **API shape:** optional `html` arg on `send_email` — backward compatible, no
  new function.

## Tasks

| # | Issue | Category | Priority | Depends on |
|---|-------|----------|----------|------------|
| 1 | [Add multipart/alternative support to send_email](https://github.com/alexturnbull7/strava-marathon-coach/issues/1) | enhancement | high | — |
| 2 | [Build render_html and wire into the --email path](https://github.com/alexturnbull7/strava-marathon-coach/issues/2) | enhancement | high | #1 |
| 3 | [Tests for HTML rendering and multipart fallback](https://github.com/alexturnbull7/strava-marathon-coach/issues/3) | test | medium | #2 |
| 4 | [Update documentation for HTML email](https://github.com/alexturnbull7/strava-marathon-coach/issues/4) | documentation | low | — |
