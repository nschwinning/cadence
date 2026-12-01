# Design — fix-stale-equity-close-in-snapshots

## Context

See proposal.md — Why. Current state:

- `compute_session_value` (backend/src/cadence/paper_trading/service.py) branches on `_market_is_open(broker)`; when closed it prices equities from `_last_official_closes`, which returns each ticker's latest `price_history` row on or before `as_of`, with no notion of how old that row may be.
- `price_history.service.ingest_latest` (idempotent upserts via `store_closes`) is only invoked from the `rebalance-daily` cron route (09:35 ET), wrapped so a failure cannot abort the rebalance. At 09:35 of day D the provider's latest completed bar is D−1.
- The `fetch-benchmarks` cron route (16:05 ET weekdays, `BENCHMARK_SCHEDULE`) already ingests benchmark closes right before the 16:15 snapshot; assets never got the same treatment.
- `fetch_benchmarks` already takes the shared `Provider` dependency (`get_market_data_provider`); asset ingestion in the same route uses the same provider instance — no per-owner fan-out, matching the 09:35 piggyback.

## Goals / Non-Goals

**Goals**

- EOD snapshots price equities at the most recent completed session's close.
- Never *silently* use a lagged close: staleness → live-quote fallback.
- No new endpoint, migration, cron slot, or frontend change.

**Non-Goals**

- Holiday-aware cron scheduling (the 09:35/16:05 slots keep firing on market holidays; the staleness fallback makes that benign).
- Intraday valuation changes — the open-market live-quote path is untouched.
- Benchmark ingestion changes.

## Decisions

### 1. Where the after-close asset ingestion runs: inside `fetch_benchmarks`

Extend the existing `POST /ai-portfolio/fetch-benchmarks` handler to also call `ingest_latest` for all tracked assets, wrapped in its own try/except (mirroring the 09:35 wrapping) so an asset-ingestion failure cannot abort benchmark ingestion or change the response.

- *Alternative: ingest inside the snapshot endpoint.* Rejected — it adds provider latency to every snapshot run (which fans out per owner) and couples snapshot success to ingestion; the 16:05 slot exists precisely for pre-snapshot data freshness.
- *Alternative: a new cron slot/endpoint.* Rejected — more compose/crontab surface for no benefit; the 16:05 slot's timing is already right.
- Response schema: extend `AIBenchmarkIngestResponse` with an `asset_closes_upserted: int` (0 on failure) so the cron result is observable; additive, nothing parses the old shape strictly.
- Note `BENCHMARK_SCHEDULE` is weekdays-only — fine: on weekends there is no new equity close to ingest, and the existing weekend snapshot path already resolves to Friday's close.

### 2. Staleness rule: "expected last completed session" from weekday arithmetic, holiday misclassification accepted as benign

In `compute_session_value`'s closed-market branch, compute the expected date of the most recent completed trading session deterministically in ET, anchored on the valuation date `as_of` (the EOD snapshot passes `as_of=today`, so the cutoff must apply to it):

- `as_of` before today (ET) → that day has fully closed: expected = `as_of` if it is a weekday, else the previous weekday.
- `as_of` is today and today (ET) is a weekday at/after the 16:00 close → expected = today.
- Otherwise → expected = the previous weekday (skip Sat/Sun).

A stored close dated before `expected` is stale: drop it from `last_closes` so the ticker falls through to the existing live-quote → avg-cost chain. A close dated on/after `expected` is fresh and used as today.

Correctness by case:

- **Normal weekday 16:15 snapshot**: expected = today; the 16:05 ingest stored today's close → used. If that ingest failed, today's stored close is absent, yesterday's is stale → live quote (≈ official close minutes after the bell). Either way the snapshot reflects today.
- **Weekend**: expected = Friday; Friday's close is fresh → used (no regression of the flat-weekend guarantee).
- **Full market holiday (the Thanksgiving case)**: a weekday, so after 16:00 the rule expects a today-close that never existed → the prior close is misclassified as stale → live-quote fallback. Benign: with no session at all, the live quote equals the prior official close, so the valuation is identical and day-over-day P&L is zero — which is exactly the desired behavior the lagged close violated.
- **Early-close day (e.g. day after Thanksgiving, 13:00 close)**: at 16:15 the 16:05 ingest already stored that day's close → fresh → used. If ingestion failed, fallback live quote still equals that day's close.

- *Alternative: ask the broker for the trading calendar.* Rejected — `Broker.is_trading_day(day)` exists, but it is an uncached Alpaca `/v2/calendar` call and closed-market valuation runs per session on every list read and dashboard refresh; the weekday rule is free, and the fallback already handles holidays correctly.
- *Alternative: "stale if older than N days".* Rejected — either misses the one-day lag (N≥1 day over a normal week) or breaks weekends (N<2 days).

Implementation seam: a pure helper `expected_last_close_date(as_of, now) -> date` computes the cutoff and `_last_official_closes` takes it as `not_before`; `compute_session_value` gains an optional `now` for deterministic tests. Unit-testable without a broker.

### 3. Keep the 09:35 ingestion

The morning run backfills/corrects: Alpaca's daily bar at 16:05 may be preliminary (IEX feed); the next morning's upsert overwrites it with the settled bar. Idempotency already exists (`store_closes` upserts per date).

## Risks / Trade-offs

- [16:05 bar not yet published by Alpaca for some tickers] → those tickers' stored closes stay at D−1, classified stale → live-quote fallback covers them; morning ingest completes the history.
- [Live-quote fallback drifts in after-hours trading] → the snapshot runs 16:15, minutes after the bell, where last-trade ≈ official close; after-hours drift of a few minutes is far smaller than the one-day lag being fixed. Holidays have no session, so no drift at all.
- [First post-deploy snapshot shows a two-day move] → one-time catch-up as valuations jump from D−1 to D closes; called out in the proposal, no action needed.
- [`as_of` callers passing historical dates] → a backdated valuation requires a close from that day itself (or the prior weekday for a weekend `as_of`); an older close falls back to quote → avg cost like any stale close. Production callers pass `as_of=today` (EOD snapshot) or nothing (live reads).

## Migration Plan

Deploy backend only; no migration, no compose change (the 16:05 slot already exists). Rollback = redeploy previous image. No data cleanup needed either way (upserts).

## Open Questions

None.
