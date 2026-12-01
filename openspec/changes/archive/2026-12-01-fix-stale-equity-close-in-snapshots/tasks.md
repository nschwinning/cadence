# Tasks — fix-stale-equity-close-in-snapshots

## 1. Staleness rule in closed-market valuation

- [x] 1.1 Add a pure helper in `paper_trading/service.py` computing the expected date of the most recent completed US-equity trading session from an ET-aware "now" (weekday at/after 16:00 ET → today; otherwise previous weekday, skipping weekends); unit-test it directly for: weekday after close → today, weekday before close → previous weekday, Saturday/Sunday → Friday, Monday before close → Friday.
- [x] 1.2 Apply the cutoff in `compute_session_value`'s closed-market branch: drop stored closes dated before the expected session date so those tickers fall through to the existing live-quote → avg-cost chain; the cutoff is anchored on `as_of` (the EOD snapshot passes `as_of=today`; a past `as_of` expects that day's own close, or the prior weekday's for a weekend). Verified by tests in 1.3.
- [x] 1.3 Valuation tests: (a) closed market, stored close == expected session date → equities marked at that close; (b) closed market, stored close one session old (stale) → live quote used; (c) stale close AND no usable quote → avg cost, valuation does not fail; (d) Saturday valuation with Friday close stored → Friday close used (not stale, flat-weekend guarantee preserved); (e) crypto still live and open-market path unchanged (existing tests stay green).

## 2. After-close asset ingestion in the 16:05 slot

- [x] 2.1 Extend the `fetch_benchmarks` route (`api/routers/ai_portfolio.py`) to also call `price_history.service.ingest_latest` for all tracked assets with the route's platform market-data provider, wrapped in try/except so a failure cannot abort benchmark ingestion or fail the response; add `asset_closes_upserted: int` to `AIBenchmarkIngestResponse` (0 on failure). Verified by tests in 2.2.
- [x] 2.2 Route tests: (a) a valid-cron-token call ingests benchmark closes AND asset closes, response carries both counts; (b) asset ingestion raising → benchmarks still ingested, 200 response with `asset_closes_upserted == 0`; (c) invalid cron token still rejected (existing test stays green).

## 3. Verification

- [x] 3.1 Backend gates green: `cd backend && uv run ruff check . && uv run mypy src/cadence` and full pytest against the 5436 test DB (`docker compose up -d db`, `TEST_DATABASE_URL=postgresql+psycopg://cadence:cadence@localhost:5436/cadence_test uv run pytest`, then `docker compose down`).
- [x] 3.2 End-to-end sanity: simulate the Thanksgiving sequence in a test — day D−1 close stored, snapshot on holiday D (market closed, no D bar, live quotes frozen at D−1 close) → session total equals the D−1 snapshot (zero day-over-day P&L for a stocks-only session).
