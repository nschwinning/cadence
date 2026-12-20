## 1. Multi-session bar history

- [x] 1.1 In `strategy_bots/market_data.py`, add a timeframe→bar-minutes parser and the lookback-days formula (design §1); `RestMarketData.latest_bars` sends `start` (RFC-3339 UTC) computed from `count`, `timeframe` and `now`. `StubMarketData` unchanged.
- [x] 1.2 Tests: `start` is sent and reaches back enough for 5Min×119, 1Hour, 1Day counts across a weekend; unknown timeframe falls back to 30 days; existing feed/sort/limit assertions still hold.

## 2. Decision outcomes from engine and sizing

- [x] 2.1 Add `DecisionOutcome` StrEnum (design §3) to `strategy_bots/constants.py`.
- [x] 2.2 `EngineOutcome.detail` set on every no-op in `ExecutionEngine.enter`/`exit` (`too_small`, `unresolved_order`, `not_filled`, `exit_blocked`); tests for each.
- [x] 2.3 `plan_entries` optional `dropped` out-mapping (`no_slot` / `too_small`); tests incl. a too-small candidate before slots run out and unlimited `max_positions`.

## 3. Persisting decisions

- [x] 3.1 `BotTickDecision` model in `strategy_bots/models.py` + Alembic migration creating `bot_tick_decisions` (down revision `a7c9e1b3d5f6`); verify upgrade/downgrade on a scratch DB.
- [x] 3.2 `_tick_session` collects items (no_fresh_data, warming_up, hold, entry results, position exits, kill-switch) and adds one record with `outcome_counts` before returning; skipped sessions add a `skipped` record. No trading behaviour changes.
- [x] 3.3 `BOT_TICK_DECISION_RETENTION_DAYS = 7` in `config.py`; prune in `run_bot_snapshots`.
- [x] 3.4 Tests: warm-up classification, no-slot, entered, stop-loss, strategy exit, exit blocked, skipped session, kill-switch, failed bot writes no record, pruning.

## 4. Read API

- [x] 4.1 Service `list_bot_decisions_page(db, bot, limit, offset)` returning rows, total and outcome totals; schemas `BotTickDecisionItemRead`, `BotTickDecisionRead`, `BotTickDecisionListResponse`; route `GET /bots/sessions/{id}/decisions` with `ReadBot`.
- [x] 4.2 Endpoint tests: pagination newest first, totals over all retained rows, limit bounds, another user's bot is refused like `/trades`.

## 5. Bot detail panel

- [x] 5.1 Types in `types/api.ts`, `useBotDecisions(sessionId, {limit, offset})` in `api/bots.ts`.
- [x] 5.2 `RecentDecisionsPanel` in `BotSessionPage.tsx` (design §9) with outcome labels, totals chips, expandable ticks, Prev/Next, empty state.
- [x] 5.3 Vitest: totals ordering, expanding a tick shows items, empty state, paging.

## 6. Verify

- [x] 6.1 Backend `uv run ruff check . && uv run mypy src/cadence && uv run pytest`; frontend `npx vitest run` and `npx tsc -p tsconfig.app.json --noEmit`.
