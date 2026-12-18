## Why

The 2026-12-18 QA database analysis surfaced four bugs that distort live paper-trading results: AI portfolios buy the real ticker `CASH` (Pathward Financial) to hold cash, stocks-only portfolios with guardrails can never be more than 60% invested, `BRK-B` can never be priced, and a strategy bot whose exit is refused retries the same sell every tick (299 refused UNP sells in six days). They are fixed together now, before any new feature work, so QA results become trustworthy.

## What Changes

- **Explicit cash in AI rebalances.** The rebalance agent's output gains a declared cash fraction (`cash_pct`, default 0). Target weights are scaled to fill `1 − cash_pct` instead of always being normalized to 100% invested, so the AI can deliberately hold cash. The guardrails' maximum-invested cap still applies on top. A run-wide prompt section, appended to every rebalance whatever the session's frozen prompt version, explains this and states that cash is never expressed as a ticker.
- **Cash pseudo-tickers are never traded by AI portfolios.** A fixed set of cash-like symbols (`CASH`, `USD`, `$CASH`, `$USD`) is excluded from the AI candidate list, dropped from AI targets (their weight becomes cash), and rejected by AI discovery. A held position in one of them is therefore exited at the next rebalance. Strategy bots and manual use of the universe are unaffected.
- **The asset-class cap only applies when a portfolio spans both classes.** For a stocks-only or crypto-only session the per-class cap is ignored at runtime: it is not enforced and not told to the AI. This fixes existing sessions with no data migration. New builds with a single-class scope store no class cap, and the build form hides the field for those scopes. The session detail shows the cap as not applicable.
- **Class-share equities are quoted with the broker's symbol.** Equity quote lookups (single and batched) and single-position lookups translate canonical tickers such as `BRK-B` to the brokerage form `BRK.B`, and return results keyed by the canonical ticker.
- **A bot backs off when its exit is refused.** When the account holds less than a bot position's quantity, the position is marked *exit blocked*. The bot stops submitting, and therefore stops journaling, refused sells for it. On each later tick it only checks whether the account now covers the quantity, and resumes the exit once it does (for example after the shortfall is fixed on the Account page). The flag is returned with the bot's positions and shown on the bot detail page. This needs a migration adding one nullable column to `bot_positions`.

## Capabilities

### New Capabilities

_None._

### Modified Capabilities

- `daily-rebalancing`: the rebalance target may declare cash, cash pseudo-tickers are never candidates or targets, and the per-class guardrail applies only to two-class scopes.
- `ai-paper-trading`: a build with a single-class scope stores no class cap; equity class-share tickers are translated at the brokerage boundary for quotes and position lookups.
- `app-shell`: the build form hides the class-cap control for single-class scopes; the session detail shows the class cap as not applicable for them.
- `strategy-bots`: a bot position whose exit is refused for an account shortfall is flagged, not retried until covered, and shown as exit-blocked on the bot detail view.

## Impact

- **Backend:** `ai_portfolio/agent.py` (`AIRebalanceResult.cash_pct`, appended cash prompt block); `ai_portfolio/executor.py` (`rebalance` sizes targets to `1 − cash_pct`); `ai_portfolio/_helpers.py` (cash pseudo-ticker filter in candidates and discovery, and scope-aware `_guardrail_caps` / `_guardrail_instruction`); `ai_portfolio/flows/rebalance.py`; `api/schemas.py` (build request drops the class cap for single-class scopes; `BotPositionRead.exit_blocked_at`); `broker/alpaca.py` (equity quotes and `get_position`); `strategy_bots/engine.py`, `strategy_bots/models.py`.
- **Migration:** a new Alembic revision adds a nullable `bot_positions.exit_blocked_at` column.
- **Frontend:** `BuildAIPortfolioCard.tsx` (class-cap field hidden for a single-class scope), the session detail guardrail facts, `BotSessionPage.tsx` (exit-blocked badge), and API types.
- **Behaviour on QA after deploy:** portfolios holding `CASH` sell it at their next rebalance. Stocks-only guardrail portfolios can invest up to their `max_invested_pct`, so their cash share drops sharply. Bot 986e77f6 stops hammering UNP until the shortfall is resolved.
- **Out of scope:** refused AI-portfolio sells (one attempt per daily run, so no retry loop), minimum trade size / drift bands, idle-bot retirement, and removing the `CASH` asset from the universe.
