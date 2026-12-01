# Fix stale equity closes in end-of-day snapshots

## Why

Every 16:15 ET end-of-day snapshot values equities one trading day behind. Closed-market valuation reads the last stored daily close from `price_history`, but those closes are only ingested at 09:35 ET — when the provider's latest completed daily bar is still *yesterday's*. So each day's snapshot (and the daily Pushover P&L report) actually reports the previous day's equity move. The bug surfaced on Thanksgiving 2026: the market was closed and the true move was zero, yet crypto-free portfolios reported a P&L — Wednesday's move arriving a day late.

## What Changes

- **Ingest asset daily closes after the close too.** The existing 16:05 ET pre-snapshot cron slot (which already ingests benchmark closes "so the daily report compares against fresh prices") additionally ingests the latest daily closes for all tracked assets. The 09:35 piggyback ingestion stays (upserts are idempotent; a possibly-preliminary 16:05 bar is overwritten the next morning).
- **Staleness fallback in closed-market valuation.** When the equity market is closed and a ticker's latest stored close is older than the most recent completed trading session, the valuation falls back to the live quote (at/after the close, the live quote ≈ the official close), then average cost — instead of silently using a lagged close. A fresh stored close (e.g. Friday's close on a Saturday snapshot) keeps being used exactly as today.

Result: a stocks-only portfolio snapshotted on day D reflects day D's own close (or the last trading day's close on weekends/holidays), and the daily P&L report shows the current day's move — zero on a full-holiday.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ai-paper-trading`: "Value equity positions at the last official close when the market is closed" — the "last official close" must be the close of the most recent *completed trading session* as of the valuation; a stored close older than that is stale and falls back to a live quote (then average cost). Also "Scheduled ingestion of benchmark index prices" is untouched; the pre-snapshot slot behavior extension lives in `price-history`.
- `price-history`: "Daily price-history ingestion" — ingestion additionally runs in the pre-snapshot (after-close) cron slot alongside benchmark ingestion, so the end-of-day snapshot can read the same day's close; a failure of the asset ingestion must not abort benchmark ingestion or the snapshot.

## Impact

- Backend only; no migration (the `price_history` table is unchanged), no new endpoint (the existing `POST /ai-portfolio/fetch-benchmarks` cron route gains the asset ingestion), no frontend change (charts already read snapshots).
- `backend/src/cadence/paper_trading/service.py` — staleness rule in `compute_session_value` / `_last_official_closes`.
- `backend/src/cadence/api/routers/ai_portfolio.py` — `fetch_benchmarks` route additionally calls `price_history.service.ingest_latest` (wrapped, platform market-data client — shared data, mirroring the 09:35 piggyback).
- Daily P&L notifications and all snapshot-derived values shift from "yesterday's equity move" to "today's equity move" on the first day after deployment (a one-time catch-up day may show a two-day move).
