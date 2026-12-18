## 1. Persistence and migration

- [x] 1.1 Add `churn_control_enabled` (Boolean, NOT NULL, `server_default="false"`), `churn_min_trade_usd` (Float, NOT NULL, `server_default="100"`), `churn_drift_band_pct` (Float, NOT NULL, `server_default="0.02"`) and `churn_min_holding_days` (Integer, NOT NULL, `server_default="5"`) to `PaperTradingSession` in `backend/src/cadence/paper_trading/models.py`, next to `include_watchlist`. Verify: `uv run mypy src/cadence` is clean.
- [x] 1.2 Create an Alembic migration in `backend/migrations/versions/` revising `d5f7b9c1e3a4` that adds the four columns with those server defaults; downgrade drops them. Verify: upgrade → downgrade → upgrade succeeds on a scratch database (never the dev `cadence` DB), then drop the scratch DB, and `alembic heads` shows one head.
- [x] 1.3 Drop the `cadence_test` database so the test schema is rebuilt with the new columns. Verify: `uv run pytest tests/test_paper_trading_api.py -q` passes.

## 2. Build-time opt-in and read model

- [x] 2.1 In `api/schemas.py`, add a shared validator or helper for the bounds (min trade 0–1,000,000, drift band 0–0.5, holding days a whole number 0–365). Add `churn_control_enabled: bool = False`, `churn_min_trade_usd = 100`, `churn_drift_band_pct = 0.02` and `churn_min_holding_days = 5` to `AIPortfolioBuildRequest`, and the four fields to `PaperTradingSessionRead`. Verify: schema unit tests for the defaults and for each out-of-range rejection.
- [x] 2.2 Carry the four fields through `AIBuildParams` (`ai_portfolio/params.py`: field, `to_payload`, `from_payload` defaulting old payloads to off/100/0.02/5), the build router mapping (`api/routers/ai_portfolio.py`), `flows/build.py` and `paper_trading/service.create_session`. Verify: an API test that builds opted in with defaults persists the values, a build without the flag persists opted out, and an old payload without the keys round-trips as off with defaults.
- [x] 2.3 Add `SessionChurnControlChangeRequest {enabled, min_trade_usd, drift_band_pct, min_holding_days}` (same bounds), `service.change_session_churn_control` and `PUT /paper-trading/sessions/{id}/churn-control` (`ActSession` dependency, returns `PaperTradingSessionRead`, 404 for an unknown session). Verify: API tests for enable, disable, 404, 422 on an out-of-range value with the row unchanged, and that a role without act permission gets 403.

## 3. Executor rules

- [x] 3.1 Add a frozen `ChurnControl(min_trade_usd, drift_band, min_holding_days, now)` dataclass and a `ChurnHold(ticker, side, rule, notional)` record (rules: `min_holding_period`, `drift_band`, `min_trade_size`, `cash_cap`, with `to_dict`) in `ai_portfolio/executor.py`. Add `churn` and `opened_at` keyword arguments to `execute_rebalance`, and reset `self.churn_holds = []` per run. Verify: mypy is clean and the existing executor tests pass unchanged.
- [x] 3.2 Implement `_apply_churn_control` after Phase 0c and before the no-op check (design D1/D3). Rule order: minimum holding period (sells only, unknown `opened_at` not held), then drift band (held ticker with non-zero target; new entries and full exits exempt; per-asset-cap trims exempt when `caps` is set), then minimum trade size (full exits exempt). A value of 0 disables its rule, and `churn is None` skips the step. Verify: executor unit tests for each rule holding and not holding, each exemption, a rule at 0, first-match recording, and a crypto-only run applying the rules.
- [x] 3.3 Implement the buy cap when at least one sell was held (design D4): budget = free cash above the reserve + remaining sell notional; scale buys proportionally, re-quantize (whole-share floor or fractional precision), and drop and record `cash_cap` for buys below the minimum tradable amount or `min_trade_usd`. Verify: unit tests showing total buy notional ≤ budget, whole-share flooring, the `cash_cap` record, and no cap applied when no sell was held.
- [x] 3.4 Verify the not-opted-in path is unchanged: a test comparing `execute_rebalance` results with `churn=None` against a representative existing scenario (same intents and orders), and a test that stop-loss `execute_close` ignores churn settings.

## 4. Flow wiring and recording

- [x] 4.1 In `ai_portfolio/flows/rebalance.py`, build `ChurnControl` from the session row only when `churn_control_enabled` (with `now` = run time) and `opened_at` from the ledger entries already read at `:182`, and pass both to `execute_rebalance`. Verify: a service test asserting the executor receives `churn` and `opened_at` for an opted-in session and `churn=None` for an opted-out one.
- [x] 4.2 Extend `_build_run_stats` (`ai_portfolio/_helpers.py`) with `churn_holds`, storing `stats["churn"] = {"holds": [...], "counts": {...}}`, and pass `executor.churn_holds` from the flow. Make sure holds do not enter `trade_results` or `actions_taken`. Verify: a flow test where holds are recorded in `run_stats` and an all-executed run with holds ends `SUCCEEDED`.
- [x] 4.3 Add a read-only `churn_holds` property to `AIPortfolioEvent` (from `run_stats["churn"]["holds"]`) and `churn_holds: list[dict[str, Any]] | None = None` to `AIPortfolioEventRead`. Verify: an API test reading a run returns the holds, and a run without holds returns null or empty.
- [x] 4.4 Opening allocation and crypto-only runs go through the same call. Verify: a service test that an opted-in crypto-only rebalance passes `churn` through.

## 5. Frontend

- [x] 5.1 Mirror the types in `frontend/src/types/api.ts`: the four session fields, the four build-request fields, `ChurnHold` and `AIPortfolioEvent.churn_holds?`. Add `changeSessionChurnControl` and `useChangeSessionChurnControl` (invalidating the session query) to `api/paperTrading.ts`. Verify: a hook test in `api/paperTrading.test.ts` for the PUT payload.
- [x] 5.2 `BuildAIPortfolioCard.tsx`: a "Reduce churn" checkbox ticked by default, revealing min trade ($, 100), drift band (points, 2) and min holding (days, 5) via `NumberField`, with a "0 turns a rule off" hint. Invalid values block submit; the drift band is sent as points / 100; unticked sends off. Verify: tests in `BuildAIPortfolioCard.test.tsx` for the default payload, opting out, and an invalid value blocking submit.
- [x] 5.3 `PaperTradingSessionPage.tsx`: a "Churn control" settings item ("Off", or the three values with a 0 rule shown as off) and, when `canAct`, an Edit → inline `ChurnControlEditor` (toggle plus three fields, same validation, in-flight and error states, "applies from the next rebalance" note). Verify: tests in `PaperTradingSessionPage.test.tsx` for the display, a read-only viewer seeing no editor, a successful save sending the payload, and an error state.
- [x] 5.4 `RunDetailPage.tsx`: a `ChurnHoldsCard` ("Held by churn control": ticker, side, notional, rule label), rendered only when `event.churn_holds` is non-empty. Verify: tests in `RunDetailPage.test.tsx` for the holds being listed and the card being absent with no holds.

## 6. Verification

- [x] 6.1 Backend gates: `cd backend && uv run ruff check . && uv run mypy src/cadence && uv run pytest` (with `TEST_DATABASE_URL` pointing at the 5436 test DB). Verify: all green.
- [x] 6.2 Frontend gates: `cd frontend && npx vitest run && npx tsc -p tsconfig.app.json --noEmit` (no prettier). Verify: all green.
- [x] 6.3 Stop any Docker container started for the gates. Verify: `docker ps` shows no Cadence container started by this work.
