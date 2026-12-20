## Context

`RestMarketData.latest_bars` (`strategy_bots/market_data.py`) calls Alpaca `GET /v2/stocks/{symbol}/bars` with `timeframe`, `limit`, `feed` and `sort=desc` but no `start`. Alpaca defaults `start` to the beginning of the current day, so the tick only ever sees today's bars. The QA dump (2026-12-18) shows entries starting exactly when each strategy's warm-up completes after 09:30 ET, and zero trades for strategies whose `required_history` exceeds one session (Trend Confirmation 87, Volatility Regime 119 five-minute bars).

`_tick_session` (`strategy_bots/service.py`) decides per position (TP/SL → strategy exit) and per symbol (strategy entry → `plan_entries` → `ExecutionEngine.enter`), but none of those decisions are persisted; only the aggregate `bot_tick_runs` row is.

## Goals / Non-Goals

**Goals:**
- Bars reach back across sessions to the requested count.
- Every active bot's tick leaves a compact, queryable record of what each symbol/position did and why.
- Viewable on the bot detail page.

**Non-Goals:**
- Changing timeframes, strategy parameters, TP/SL semantics or sizing (release 18 work).
- Recording decisions for stopped-session flattening (already visible as trades).
- Dashboard-level aggregation across bots.

## Decisions

1. **Start from the count, generously.** `latest_bars` computes `start = now − lookback` with `lookback_days = ceil(count × bar_minutes / 390) × 7 / 5 + 5` (whole calendar days; 390 = minutes in a regular session; ×7/5 covers weekends; +5 covers holidays and sparse IEX bars). `bar_minutes` is parsed from the Alpaca timeframe string (`5Min`, `1Hour`, `1Day`, `1Week`, `1Month`; a day counts 390 minutes, a week 5 days, a month 21 days); an unparseable timeframe falls back to 30 days. `sort=desc` + `limit` still keeps only the newest `count` bars, so a wide window costs one page. Alternative considered: a fixed lookback setting — rejected because it silently breaks again when a strategy or timeframe needs more.
   Extended-hours bars, if the feed returns them, only add bars and make the window more than sufficient.

2. **One row per bot per tick, JSON items.** New table `bot_tick_decisions`: `id`, `bot_session_id` (FK `bot_sessions`, `ON DELETE CASCADE`), `ticked_at`, `skipped` (bool), `outcome_counts` (JSONB `{outcome: n}`), `items` (JSONB list of `{ticker, phase, outcome, reason}`; `phase` ∈ `entry` | `position` | `session`), `created_at`. Indexes `(bot_session_id, ticked_at)` and `(ticked_at)` for pruning. Per-symbol rows were rejected: ~10k rows/day for a 131-symbol bot, for data only ever read per tick.
   Strategy reasons include numbers, so totals are by engine-level `outcome`, never by reason text.

3. **Outcomes** — `DecisionOutcome` StrEnum: `no_fresh_data`, `warming_up`, `hold`, `entered`, `no_slot`, `too_small`, `unresolved_order`, `not_filled`, `take_profit`, `stop_loss`, `strategy_exit`, `exit_blocked`, `drawdown_kill_switch`.
   - Warm-up is decided by the engine: `len(bars) < params.required_history` → `warming_up` (the strategy's own reason is kept as the item's reason). This is exact and doesn't depend on strategy wording.
   - A TP/SL or strategy exit whose sell didn't happen takes the engine's no-op cause (`unresolved_order`, `exit_blocked`, `not_filled`) instead of the exit outcome.

4. **Engine reports why it did nothing.** `EngineOutcome` gains `detail: str | None` set on every `noop` (`unresolved_order`, `not_filled`, `exit_blocked`, `too_small` for `shares < 1`). Existing callers read only `action`/`trade`, so they are unaffected.

5. **Sizing reports dropped candidates.** `plan_entries` gains an optional `dropped: dict[str, str] | None` out-mapping: the ticker of each candidate not planned → `no_slot` (slots exhausted) or `too_small` (fewer than one share after budget, cash, per-name cap and buffer). The return value is unchanged, so its other callers and tests are untouched.

6. **Written inside the bot's own unit of work.** The record is added to the session just before `_tick_session` returns, so it commits with the bot's trades and rolls back with them when the bot fails (the failure state already covers that tick). A session skipped for lack of fresh data writes a `skipped=True` record with one `session`/`no_fresh_data` item. The kill-switch branch writes one `drawdown_kill_switch` item per liquidated position (or the engine's no-op cause).

7. **Retention** — new `BOT_TICK_DECISION_RETENTION_DAYS = 7`, pruned in `run_bot_snapshots` next to `_prune_tick_runs`.

8. **Read API** — `GET /bots/sessions/{id}/decisions?limit=20&offset=0` (limit 1–100), `ReadBot` dependency like `/trades`. Response `{items: [{ticked_at, skipped, outcome_counts, decisions: [{ticker, phase, outcome, reason}]}], total, outcome_totals}`. Totals sum `outcome_counts` over the bot's retained rows in Python (≤ ~550 small dicts per bot).

9. **Panel** — `RecentDecisionsPanel` in `BotSessionPage.tsx` below the trade ledger: outcome totals as labelled count chips (largest first), then the page of ticks (local time, non-zero counts), each a `<details>` listing `ticker — outcome label — reason`, Prev/Next like the trade ledger, empty state "No decisions recorded yet".

## Risks / Trade-offs

- [Behaviour change on deploy: bots can enter at 09:35 on yesterday's history; idle orchestrator bots start trading] → intended; call it out in the release notes and watch the first QA day.
- [Indicators span overnight gaps, so a gap can trigger a crossover at the open] → accepted; matches the continuous-history assumption of the course strategies. Timeframe/strategy fit is release-18 work.
- [JSON volume for large-universe bots: ~131 items × 78 ticks × 7 days ≈ 70k items / ~5 MB per bot] → acceptable; bounded by retention.
- [Alpaca's start default is inferred from docs and entry times, not tested live] → the fix is correct either way (an explicit start is never worse); verify on QA by entries/`warming_up` counts before 10:30 ET.

## Migration Plan

Alembic revision creating `bot_tick_decisions` (down revision `a7c9e1b3d5f6`); downgrade drops the table. Verify on a scratch DB. No backfill. Rollback to 17.1 is safe after downgrade or with the table left in place (unused).
