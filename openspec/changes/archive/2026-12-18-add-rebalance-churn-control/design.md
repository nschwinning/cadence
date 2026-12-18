## Context

`AIPortfolioExecutor.execute_rebalance` (`backend/src/cadence/ai_portfolio/executor.py:583`) works in phases:
- **Phase 0a:** price each ticker.
- **Phase 0b:** redeploy weight from targets it can't execute, then apply `enforce_guardrails` (`:816`).
- **Phase 0c:** size each ticker into an `_OrderIntent` (`:825-855`). Equities go through `_plan_equity` (`:1144`, whole shares, `|delta| < 1` no-op at `:1207`). Crypto and fractionable equities go through `_plan_fractional` (`:1236`, minimum-notional no-op at `:1261`).
- **No-op check:** a buy-only plan with no deployable cash is skipped (`:860-867`).
- **Phases 1–2:** submit sells first, wait for them to fill, then submit buys (`:870-910`).

The flow `ai_portfolio/flows/rebalance.py` builds `positions` from the ledger (`:182-203`). That ledger is `SessionPosition` rows, whose `opened_at` (`paper_trading/models.py:544`) is set on the first buy and not reset by top-ups. The flow calls the executor at `:678-690`, and the crypto-only and opening-allocation runs use the same call.

Stop-loss exits take a different route: `stop_loss.py` calls `execute_close`, not `execute_rebalance`. Scope-narrowing liquidations and session close also use their own paths.

Per-session settings are columns on `PaperTradingSession`; watchlist inclusion (`:286`) is the latest example. They are carried through `AIPortfolioBuildRequest` (`api/schemas.py:1065`), `AIBuildParams` (`ai_portfolio/params.py:45/69/112`), the router (`api/routers/ai_portfolio.py:116-146`), `flows/build.py:158` and `paper_trading/service.create_session` (`:92`). The pattern for editing a setting after build is `PUT /sessions/{id}/benchmark` (`api/routers/paper_trading.py:501`) with `service.change_session_benchmark` (`paper_trading/service.py:310`).

Run outcomes are recorded in two places:
- `actions_taken`: `TradeResult.to_dict`, which the UI reads.
- `run_stats`: built by `_build_run_stats` (`ai_portfolio/_helpers.py:785`), which already carries guardrail observations under `stats["guardrails"]` and is not exposed through the API.

The event status is `PARTIAL` whenever any `TradeResult` is not executed (`flows/rebalance.py:766`).

## Goals / Non-Goals

**Goals:**
- A per-session opt-in that can be edited after build, with three independent rules. Setting a rule to 0 turns it off.
- Behaviour for sessions that are not opted in stays byte-identical.
- No overspend when held-back sells would have funded the buys.
- Held-back orders are visible on the run, without making the run partial.

**Non-Goals:**
- Changing the AI prompt, for example telling the agent about the band. Churn control is deterministic, and the AI keeps proposing full targets.
- Per-lot holding ages. `opened_at` is per position and not reset by top-ups, which is accepted.
- Applying the rules to stop-loss, close, scope liquidation, strategy bots or orchestrators.
- Backfilling or opting in existing sessions automatically.

## Decisions

### D1. A post-planning filter, not changes inside `_plan_*`

After Phase 0c and before the no-op check, a new `_apply_churn_control(...)` step goes through `sell_intents` and `buy_intents` and drops the ones held back.

Each dropped intent becomes a `ChurnHold(ticker, side, rule, notional)`, stored on `self.churn_holds`, which is reset at the start of each run like `skipped_noop`. The sizing helpers stay pure and unchanged, so sessions that are not opted in take exactly today's path because the filter is skipped when `churn is None`.

Alternative considered: thread the thresholds into `_plan_equity` and `_plan_fractional`. Rejected because it touches every sizing path and makes the "first matching rule" record harder.

### D2. Inputs: a `ChurnControl` dataclass plus `opened_at`

`execute_rebalance` gains two keyword arguments:
- `churn: ChurnControl | None = None`, a frozen dataclass with `min_trade_usd`, `drift_band`, `min_holding_days` and `now: datetime`.
- `opened_at: dict[str, datetime] | None = None`.

The flow builds `ChurnControl` from the session row only when `churn_control_enabled`. It builds `opened_at` from the same ledger list it already reads (`{e.ticker: e.opened_at for e in ledger}`), mirroring how `blocked` is passed in.

`now` is injected so tests are deterministic.

The holding age is `now - opened_at < timedelta(days=N)`, measured in calendar time. A Friday buy with N=5 therefore becomes sellable the following Wednesday at the same time. This was preferred over counting trading days because it is simpler and predictable.

### D3. Rule order and per-intent context

Rules are checked in this order: minimum holding period (sells only), then drift band, then minimum trade size. The first match is recorded.

What each check uses:
- **Notional:** `quantity * price` of the intent.
- **Current weight:** `pos.quantity * price / net_base`. This uses the same base the targets were sized against, so the band compares like with like.
- **Target weight:** `final_weight[ticker]`.
- **Full exit:** the ticker is held and its `final_weight` is about 0.

Exemptions:
- Full exits are exempt from the drift band and from the minimum trade size, but **not** from the minimum holding period, by user decision.
- New entries (no `pos`) are exempt from the drift band.

Guardrail interaction: the drift band never holds back a trim when the session has `caps` and the position's current weight exceeds `caps.max_per_asset`. This keeps a position that rose above its cap from staying above it inside the band. The minimum holding period still applies to such a trim, because the user asked for no sells within N days.

### D4. Buy cap when sells are held back

Buys are sized on the assumption that every planned sell happens. When at least one sell intent is held back, the value of that position stays invested and the buys could overspend.

After filtering, the executor computes `budget = max(unallocated_cash - reserve, 0) + Σ notional(remaining sells)`, where `reserve = base - net_base`, exactly like the existing no-op check. If `Σ notional(buys) > budget`, each buy is scaled by `budget / Σ` and re-quantized:
- floor to whole shares for non-fractionable equities;
- round down to the asset precision otherwise.

A buy that then falls below its minimum tradable amount or `min_trade_usd` is dropped and recorded with rule `cash_cap`.

The cap only runs when a sell was held back. That keeps runs that are not opted in, and opted-in runs without held sells, identical to today. When `unallocated_cash` is `None` (callers that don't pass it), the cap uses only the remaining-sell notional, which is conservative. The flow always passes it.

Alternative considered: re-run sizing with the held positions pinned at their current weight. It is more precise but re-enters Phase 0b and 0c redistribution; the proportional cap is simpler and safe.

### D5. Recording and exposure

Holds are not `TradeResult`s, so they do not affect `orders.executed/skipped`, `all_executed` or the event status, and they are not added to `actions_taken`, whose length the UI shows as "orders placed".

The flow passes `executor.churn_holds` to `_build_run_stats(churn_holds=...)`, which stores `stats["churn"] = {"holds": [...], "counts": {rule: n}}`.

To show holds without exposing all of `run_stats`, `AIPortfolioEvent` gets a read-only `churn_holds` property that returns `(run_stats or {}).get("churn", {}).get("holds")`. `AIPortfolioEventRead` gets `churn_holds: list[dict[str, Any]] | None = None`, filled through `from_attributes`. No migration is needed for this.

A run where everything was held back and nothing was planned to execute ends as SUCCEEDED with zero trades. It follows the existing path; the buy-only no-op check still runs after the filter.

### D6. Persistence and API

There are four new `PaperTradingSession` columns:

| Column | Type | Server default |
|---|---|---|
| `churn_control_enabled` | Boolean, NOT NULL | `false` |
| `churn_min_trade_usd` | Float, NOT NULL | `100` |
| `churn_drift_band_pct` | Float, NOT NULL | `0.02` |
| `churn_min_holding_days` | Integer, NOT NULL | `5` |

The migration revises `d5f7b9c1e3a4`.

Validation bounds (0–1,000,000 / 0–0.5 / 0–365) live in a shared Pydantic mixin or helper used by both `AIPortfolioBuildRequest` and the new `SessionChurnControlChangeRequest {enabled, min_trade_usd, drift_band_pct, min_holding_days}`.

The build request defaults `churn_control_enabled` to `False` at the API level, consistent with the other opt-ins and with existing API clients. The **frontend** ticks it by default.

`AIBuildParams` carries the four fields, and `from_payload` defaults them for old payloads. `create_session` persists them.

The endpoint is `PUT /api/v1/paper-trading/sessions/{id}/churn-control`, with the same `ActSession` dependency as the benchmark change. It calls `service.change_session_churn_control` and returns `PaperTradingSessionRead`. It answers 404 for an unknown session and 422 for invalid values, which Pydantic rejects.

### D7. Frontend

- **`BuildAIPortfolioCard.tsx`:** add `churnEnabled` state, default `true`, plus three value states, next to the watchlist and guardrail controls. Reuse `NumberField` for the inputs. The drift band is entered in points and sent as points / 100. Invalid values block `canSubmit`.
- **`PaperTradingSessionPage.tsx`:** add a "Churn control" `<dt>/<dd>` item in the settings list, near "Risk guardrails". It shows the values or "Off", with 0 shown as "off" per rule. When `canAct`, an "Edit" button opens an inline `ChurnControlEditor`, modelled on `BenchmarkSwitcher`'s in-flight and error handling, which uses the new `useChangeSessionChurnControl` hook in `api/paperTrading.ts`. That hook invalidates the session query.
- **`RunDetailPage.tsx`:** add a `ChurnHoldsCard` next to `SkippedTradesCard`, rendered only when `event.churn_holds?.length`.
- **Formatting:** follow the project's existing style. Do not run prettier.

## Risks / Trade-offs

- **The band lets positions drift from targets and caps.** A 2-point band can leave the invested fraction slightly above `max_invested` or a class slightly off. Mitigations: the per-asset cap trim is exempt from the band (D3), and the user can tune the band or set it to 0.
- **The minimum holding period overrides AI exits,** including a sell on a reversal signal. This is accepted per the user's decision. Stop-loss remains the safety net.
- **The proportional buy cap is approximate** (D4). Whole-share flooring can leave a little cash undeployed. That is acceptable, and the next run corrects it.
- **`opened_at` is not reset by top-ups.** A position bought long ago and topped up yesterday is treated as old. That is acceptable for this rule.
- **Existing portfolios stay opted out** until the owner enables churn control on the detail page, so QA's churn continues until then. This was chosen deliberately.

## Migration Plan

- The new Alembic revision adds four columns with server defaults. Downgrade drops them.
- Verify upgrade → downgrade → upgrade on a scratch database. Never use the dev `cadence` database.
- Migrations run on backend start. No data backfill is needed.

## Open Questions

None. The user decided on opt-in, editability, defaults and the rule semantics.
