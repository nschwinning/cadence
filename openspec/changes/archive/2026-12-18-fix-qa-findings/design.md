## Context

See proposal.md (Why) for the four QA findings. Relevant current state:

- `executor.rebalance` normalizes the AI's target weights to sum 1 (or, with guardrails, `enforce_guardrails` normalizes, clamps per asset and per class, then scales to `max_invested`). The AI has no way to say "hold cash", so it targeted the real ticker `CASH`.
- `_guardrail_caps` / `_guardrail_instruction` (`ai_portfolio/_helpers.py`) build caps from the frozen session config with no knowledge of the asset scope. A missing cap already maps to `1.0` (no-op).
- Rebalance prompts are versioned and frozen per session, but run-wide blocks (`_run_context_block`, `_guardrails_block`) are appended to every run whatever the version.
- `AlpacaBroker._batch_crypto_quotes` already translates canonical → brokerage symbols and maps results back; the equity paths (`get_quote`, `_batch_equity_quotes`, `get_position`) pass the canonical ticker raw.
- `StrategyEngine.exit` catches `WouldShortError` and returns a no-op; the gateway has already journaled a REFUSED intent, so every tick adds another one.

## Goals / Non-Goals

**Goals:**
- Fix existing QA sessions at runtime, without a data migration for the AI-portfolio fixes.
- Keep a declared cash of 0 byte-identical to today's sizing, so sessions whose AI never declares cash behave exactly as before.

**Non-Goals:**
- No new prompt version. Cash guidance goes into a run-wide block, not into the versioned prompt text.
- No back-off for AI-portfolio refused sells: they happen at most once per scheduled run.
- No cleanup of historical `CASH` trades or refused-intent rows.

## Decisions

### 1. Declared cash is a field on the structured output, applied after guardrails

`AIRebalanceResult` gains `cash_pct: float = Field(0.0, ge=0, le=1)`. The description changes from "weights sum to ~1.0" to "weights plus cash_pct sum to ~1.0". The existing positive-weight normalization is kept, and the executor then multiplies the normalized weights by `invested = 1 − cash_pct`:

- **No guardrails:** each weight is normalized, then multiplied by `invested`.
- **Guardrails:** `enforce_guardrails` runs unchanged. Its output, which already sums to at most `max_invested`, is multiplied by `min(1, invested / max_invested)`. The result is that `invested_total = min(invested, max_invested)`.

An equivalent, simpler way to apply this is to pass `max_invested = min(caps.max_invested, invested)` into `enforce_guardrails` through `dataclasses.replace`. This is the chosen implementation, because the per-asset and per-class clamping then sees the real budget.

Note that `cash_pct = 1` or "no positive targets" produce `invested = 0`, which sells everything (the existing zero-weight path).

- *Alternative: stop normalizing, and use the raw weights as fractions.* Rejected. The AI's weights rarely sum to exactly 1, so the sizing would drift run to run, and old sessions would change behaviour.
- *Alternative: a `CASH` target row with special handling.* Rejected. It overloads tickers, which is the very bug being fixed.

The cash fraction is passed in as a new `rebalance(..., cash_fraction: float = 0.0)` parameter. The flow reads it from the agent result, so other callers (build, savings plan, stop-loss) default to 0 and stay unchanged. It is persisted automatically, because the AI output is already stored as the result JSON.

### 2. Cash prompt guidance is a run-wide appended block

A `_cash_block()` is appended next to `_run_context_block` for the equity rebalance and the crypto-only rebalance. This sidesteps the frozen prompt versions, the same way the run-context and guardrail blocks do. An older frozen prompt may still say "weights sum to 1". The appended block explicitly overrides that by stating that weights plus `cash_pct` sum to 1, so the two do not conflict.

### 3. Cash pseudo-tickers: one constant, three filters

`CASH_PSEUDO_TICKERS = frozenset({"CASH", "USD", "$CASH", "$USD"})` goes in `ai_portfolio/_helpers.py`, with an `is_cash_pseudo_ticker(t)` helper that does a case-insensitive, stripped comparison. It is applied in three places:

1. **`_candidates_from_universe`**: the ticker is skipped.
2. **The flow, before `executor.rebalance`**: matching targets are dropped and their weight is added to `cash_fraction`. The arithmetic is `cash_fraction = (cash_pct + dropped_weight) / (sum(all target weights) + cash_pct)`, clamped to [0, 1] and set to 0 when the denominator is 0. With no pseudo-ticker it is just `cash_pct`, renormalized. This is done in the flow rather than the executor so the executor stays a generic sizer.
3. **`_add_discovered_assets`**: the ticker is skipped.

A held `CASH` position is not a target, so the existing "sell holdings not in targets" path exits it. No special case is needed.

### 4. Scope-aware caps computed at the call site

`_guardrail_caps` and `_guardrail_instruction` gain a keyword `asset_scope: AssetScope`. When the scope is not `BOTH`, the per-class value is treated as `None`: the cap becomes `1.0` and the instruction omits the class line. `rebalance.py` already has `asset_scope` (line 153), so it passes it at both call sites. `_guardrails_block` renders the class cap only when it is present. Missing scope metadata resolves to `BOTH`, which matches the existing default.

Build-side, the `_default_guardrails` validator in `api/schemas.py` sets `max_asset_class_pct = None` when `asset_types != both`, after it fills the defaults. The class cap is therefore never persisted for single-class builds.

- *Alternative: a data migration nulling the class cap on existing single-class sessions.* Rejected. The runtime rule already covers them, and it stays correct if the scope later changes through the detail view.

### 5. Equity symbol translation mirrors the crypto batch path

In `AlpacaBroker`, `get_quote`'s equity branch (quotes/latest and the trades/latest fallback), `_batch_equity_quotes` and `get_position` call `to_alpaca_symbol(symbol)` before building the URL or query. `_batch_equity_quotes` builds an `alpaca → canonical` map and re-keys the response, as `_batch_crypto_quotes` does. Translation is idempotent for plain tickers, so callers that already pass brokerage symbols are unaffected.

### 6. Bot exit back-off: a nullable timestamp on the position

A new migration adds `bot_positions.exit_blocked_at TIMESTAMPTZ NULL`. Changes in `StrategyEngine.exit`:

- **Position already exit-blocked:** call `gateway.held_quantity(position.alpaca_symbol)`, which is the guard's own lookup.
  - If the held quantity is below the position quantity, return `noop` without calling `sell`. Nothing is journaled.
  - Otherwise, fall through to the normal sell.
- **Normal sell:** if it raises `WouldShortError`, set `exit_blocked_at = now` if it is not already set, and return `noop`.
- **Successful submit:** clear `exit_blocked_at`. The position row is normally deleted or reduced on fill anyway, so this clear mostly matters for partial cases.

The check lives in the engine, not the gateway, so the gateway's contract stays simple: "one sell call, one journal row". The engine already owns the per-tick decision. All four callers (drawdown, risk, signal, stopped-bot flatten) go through `exit`, so they inherit the behaviour.

`BotPositionRead` gains `exit_blocked_at: datetime | None`. The TS type gains the field, and `BotSessionPage` renders an amber badge with the Account-page hint.

- *Alternative: an exponential back-off timer.* Rejected. It would still journal refusals and doesn't tie resumption to the actual cause, which is account coverage.

## Risks / Trade-offs

- **QA portfolio behaviour shift.** Stocks-only guardrail portfolios jump from ≤60% invested to up to `max_invested` at their next rebalance, which could mean large buy days. Mitigation: this is the intended fix. Call it out in the release notes.
- **The AI over-uses cash.** A model may declare a large `cash_pct` routinely. Mitigation: the block frames cash as a deliberate risk-off choice, and the declared value is persisted per run, so it can be monitored in later QA analyses.
- **A held `CASH` position is sold at the next rebalance.** This may realize a small P&L. It is accepted as intended.
- **The `held_quantity` check costs one positions call per tick per blocked position.** This is negligible, because blocked positions are rare.
- **A blocked bot never resumes if the user never fixes the shortfall.** Mitigation: the badge and hint make the state visible. Idle-bot retirement is out of scope.

## Migration Plan

- One Alembic revision adds the nullable `bot_positions.exit_blocked_at` column. It is additive with no backfill, and the downgrade drops the column.
- Deploy the usual way. Existing sessions pick up the scope-aware caps and the cash block at their next rebalance.
- Rollback: revert the code and downgrade the migration. `cash_pct` lives only inside stored result JSON, so it needs no rollback.
