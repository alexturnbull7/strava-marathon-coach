# Spec: Trend intelligence section

- **Status:** in review (PR open)
- **Epic:** [#10 epic: Trend intelligence in coaching brief](https://github.com/alexturnbull7/strava-marathon-coach/issues/10)
- **Created:** 2026-07-22

## Design mockup

![Trend section mockup](trend-intelligence-mockup.png)

## Goal

Add a "Trend — are you improving?" section near the top of the coaching brief
showing retrospective week-over-week trajectory (projection, volume ramp-rate,
long-run progression, stagnation) in both the markdown and HTML briefs.

## Background

The brief is a point-in-time snapshot — it says where you stand today but not
whether you're getting closer to sub-3. All the raw material (dated
best-efforts, gap-filled weekly volume) already exists in `metrics.py`; nothing
assembles it into a trend.

## Requirements

1. `src/trends.py` provides pure `build_trend(runs, today, weeks=8)` returning a
   per-week series: for each of the last 8 completed weeks, the **retrospective**
   marathon projection (median Riegel from best-efforts dated on/before that
   week, within the recency window) plus that week's volume and long-run.
2. **Acute:chronic ratio** = most recent completed week's mileage ÷ trailing
   ~4-week average; classify high (>1.5, injury risk) / low (<0.8, detraining) /
   ok.
3. **Long-run progression**: current peak vs the 20mi target.
4. **Stagnation**: gap-to-goal not improving over the last 3 weeks → warning.
5. `render_markdown` and `render_html` include a "Trend" section immediately
   after the summary. Markdown: compact text/table + triggered flags. HTML: KPI
   values, a static inline SVG sparkline of the projection trend, colored flag
   callouts.
6. Injury and stagnation flags render only when triggered; the projection-trend
   and long-run signals always show.
7. Email-safe: SVG is a static inline string (no JS/canvas), with a numeric
   fallback.
8. Pure logic unit-tested; brief tests assert the Trend section, `<svg>`
   sparkline, and triggered-only flag behavior.
9. Sparse/short history degrades gracefully — no errors.

## Out of scope

- Persisted snapshot history (retrospective only).
- Chart.js / canvas / JavaScript in email.
- New third-party dependencies.
- Changing existing sections beyond inserting the Trend section.

## Decisions (from the design review)

- **Placement:** near the top, right after the summary.
- **Window:** 8 weeks.
- **Flags:** injury and stagnation show only when triggered.
- **Sparkline:** static inline SVG (email clients don't run JS).

## Tasks

| # | Issue | Category | Priority | Depends on |
|---|-------|----------|----------|------------|
| 1 | [#6 trends.py: retrospective projections, ACWR, stagnation](https://github.com/alexturnbull7/strava-marathon-coach/issues/6) | enhancement | high | — |
| 2 | [#7 Render Trend section in briefs](https://github.com/alexturnbull7/strava-marathon-coach/issues/7) | enhancement | high | #6 |
| 3 | [#8 Tests](https://github.com/alexturnbull7/strava-marathon-coach/issues/8) | test | medium | #7 |
| 4 | [#9 Docs](https://github.com/alexturnbull7/strava-marathon-coach/issues/9) | documentation | low | — |
