## Why

The QA analysis of 2026-12-18 showed strategy bots rarely trade and lose money. The main cause is a bug: the bar fetch (`RestMarketData.latest_bars`) asks Alpaca for the newest N bars without a `start`, and Alpaca then returns only the current day's bars. Every indicator restarts each morning, bots cannot enter until their warm-up has elapsed (MA 5/12 not before ~10:50 ET), positions opened late carry overnight without a strategy exit, and strategies needing more bars than one session holds (Trend Confirmation 87, Volatility Regime 119 five-minute bars vs ~78 per day) can never trade — four orchestrator bots made zero trades in 2–4 weeks.

A second gap: the engine records ticks only in aggregate (`bot_tick_runs`), so "why didn't this bot trade?" cannot be answered from data. Ships as fix branch `release/2026.17.2`.

## What Changes

- The bar fetch passes a `start` far enough back (in calendar days, derived from the requested bar count and the timeframe, covering weekends and holidays) that the newest `count` bars are returned across sessions, not just today's. Indicators keep their history overnight; freshness checking is unchanged.
- Every processed or skipped active bot gets one **tick decision record** per tick: per traded symbol, what happened and why — no fresh data, warming up (fewer bars than the strategy needs), hold (with the strategy's reason), entry signal and its result (entered, no free position slot, too small for the budget/cash, unresolved earlier order, not filled), and per open position its exit result (take-profit, stop-loss, strategy exit, hold, exit blocked, unresolved order, not filled), plus the drawdown kill-switch. Each record also stores counts per outcome.
- Decision records older than the tick-run retention (7 days) are pruned by the daily bot snapshot job.
- New read endpoint `GET /bots/sessions/{id}/decisions` (paginated, newest first) with a per-outcome summary over the retained window.
- Bot detail page gains a "Recent decisions" panel: the outcome summary for the retained window and the latest ticks, each expandable to its per-symbol decisions.

## Capabilities

### New Capabilities

_None._

### Modified Capabilities

- `strategy-bots`: market-data requirement gains multi-session bar history; new requirements for the per-bot tick decision log and its display on the bot detail page.

## Impact

- Backend: `strategy_bots/market_data.py` (start parameter), `strategy_bots/service.py` (`_tick_session` collects decisions, pruning), `strategy_bots/engine.py` (`EngineOutcome` carries why an enter/exit was a no-op), `strategy_bots/models.py` (new `BotTickDecision`), `config.py` (retention setting), `api/routers/bots.py` + `api/schemas.py` (endpoint).
- Migration: new table `bot_tick_decisions` (down revision `a7c9e1b3d5f6`).
- Frontend: `api/bots.ts`, `types/api.ts`, `pages/bots/BotSessionPage.tsx` (new panel).
- Behaviour change on deploy: bots can enter from the first tick of the day, and the four idle orchestrator bots can start trading. Indicator series now span overnight gaps (intended; the course strategies assumed continuous history).
- Storage: one row per active bot per tick (~78/day) with a JSON list sized by the bot's symbol count, kept 7 days.
