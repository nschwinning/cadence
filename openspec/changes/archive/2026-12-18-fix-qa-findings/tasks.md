## 1. Explicit cash in AI rebalances

- [x] 1.1 Add `cash_pct: float = Field(0.0, ge=0, le=1)` to `AIRebalanceResult` in `ai_portfolio/agent.py` and update the weights description to "target weights plus cash_pct sum to ~1.0"; verify with a unit test that the default is 0 and that out-of-range values are rejected
- [x] 1.2 Add `_cash_block()` and append it to every equity and crypto-only rebalance input alongside `_run_context_block`; verify with a prompt-builder test that the block is present for an older frozen prompt version and states that cash is never a ticker
- [x] 1.3 Add `cash_fraction: float = 0.0` to `executor.rebalance`: scale normalized targets by `1 − cash_fraction`, and with guardrails pass `max_invested = min(caps.max_invested, 1 − cash_fraction)` into `enforce_guardrails`; verify with executor tests for 0.2 cash without guardrails (50/30/20), cash 0 unchanged sizing (weights summing to 0.8 still fill 100%), cash combined with max_invested (0.3 → 70%, 0.02 → 95%), and cash 1.0 (sells everything, no buys)

## 2. Cash pseudo-tickers

- [x] 2.1 Add `CASH_PSEUDO_TICKERS` and `is_cash_pseudo_ticker()` (case-insensitive, stripped) in `ai_portfolio/_helpers.py`; verify with a unit test covering `CASH`, `usd`, `$Cash`, `$USD` and a negative case
- [x] 2.2 Skip pseudo-tickers in `_candidates_from_universe` and in `_add_discovered_assets`; verify with tests that an eligible `CASH` universe asset is not a candidate and that a `USD` target is not added to the universe
- [x] 2.3 In `flows/rebalance.py`, drop pseudo-ticker targets and fold their weight into `cash_fraction = (cash_pct + dropped) / (sum(weights) + cash_pct)` (clamped, 0 when the denominator is 0) before calling `executor.rebalance`, for both the equity and crypto-only paths; verify with a flow test that A 0.6 + `CASH` 0.4 sizes A at 60%, places no `CASH` order, and sells a held `CASH` position

## 3. Scope-aware asset-class cap

- [x] 3.1 Add a keyword `asset_scope` to `_guardrail_caps` and `_guardrail_instruction`, treating the class cap as absent unless the scope is `BOTH`; make `_guardrails_block` omit the class line when it is absent; verify with unit tests for stocks-only, crypto-only and both
- [x] 3.2 Pass `asset_scope` at both call sites in `flows/rebalance.py` (missing metadata → both); verify with a flow test that a stocks-only guardrail session with a persisted 60% class cap invests up to `max_invested`, and that a both-scope session is still capped at 60% per class
- [x] 3.3 In `api/schemas.py` `_default_guardrails`, set `max_asset_class_pct = None` when `asset_types` is not both (after defaults are filled); verify with schema/endpoint tests that a stocks-only build persists no class cap and a both build persists the default

## 4. Equity class-share symbols at Alpaca

- [x] 4.1 Translate via `to_alpaca_symbol` in `AlpacaBroker.get_quote` (the equity quotes/latest path and the trades/latest fallback) and in `get_position`; verify with mocked-HTTP tests that `BRK-B` requests `BRK.B`
- [x] 4.2 In `_batch_equity_quotes`, request brokerage symbols and re-key results to the canonical tickers (mirroring `_batch_crypto_quotes`); verify with a mocked-HTTP test that `["AAPL", "BRK-B"]` returns keys `AAPL` and `BRK-B`

## 5. Bot exit back-off

- [x] 5.1 Add `exit_blocked_at: Mapped[datetime | None]` to `BotPosition` and an Alembic revision adding the nullable `bot_positions.exit_blocked_at` column (downgrade drops it); verify that `alembic upgrade head` / `downgrade -1` / `upgrade head` succeeds on a scratch DB (never the dev `cadence` DB)
- [x] 5.2 In `StrategyEngine.exit`, when the position is exit-blocked and `held_quantity` is still short, return noop without calling `sell`; on `WouldShortError`, set `exit_blocked_at` if unset; clear it on a submitted exit; verify with engine tests: the first refusal flags the position and journals exactly one intent, later short ticks journal nothing and submit nothing, and a covered tick submits the sell and clears the flag
- [x] 5.3 Add `exit_blocked_at: datetime | None` to `BotPositionRead` and to the TS bot-position type; verify with an API test that the positions endpoint returns the field
- [x] 5.4 Render an amber "Exit blocked" badge with an Account-page hint on blocked positions in `BotSessionPage.tsx`; verify with a vitest test that the badge shows for a blocked position and is absent otherwise

## 6. Frontend guardrail class cap

- [x] 6.1 In `BuildAIPortfolioCard.tsx`, hide and skip validation of the max-per-asset-class field when the scope is stocks or crypto, and send `max_asset_class_pct: null` then; verify with vitest that stocks-only hides the field and sends null, and that both shows it and sends the value
- [x] 6.2 In the session detail guardrail facts, show the class cap as "Not applicable" for a single-class scope, and as "None" when the scope is both with no persisted cap; verify with a vitest test of both cases

## 7. Verification

- [x] 7.1 Backend gates pass: `cd backend && uv run ruff check . && uv run mypy src/cadence && TEST_DATABASE_URL=postgresql+psycopg://cadence:cadence@localhost:5436/cadence_test uv run pytest` (drop `cadence_test` first because the model changed)
- [x] 7.2 Frontend gates pass: `cd frontend && npx vitest run && npx tsc -p tsconfig.app.json --noEmit` (only the 3 known axios-mock TS errors are allowed)
- [x] 7.3 Tear down any Docker containers started for the test run
