## Why

The 2026-12-18 QA analysis showed AI portfolios trading like short-term momentum books: the median position was held 3–4 days, turnover was 16–36× capital in about two months, and 40% of one portfolio's trades were under $100. Most of those small trades were trims back toward target weights. They cost fees and slippage, and they produce the tiny fractional orders behind the refused sells. Portfolios need an optional brake on rebalances that churn.

## What Changes

- New per-portfolio **"Reduce churn"** opt-in with three values. A value of 0 disables that rule.
  - **Minimum trade size:** default $100. Skip any buy or sell whose notional is below it. Full exits of positions dropped from the targets still go through.
  - **Drift band:** default 2 percentage points, stored as `0.02`. A held position that stays in the targets gets no order while its current weight is within the band of its target weight. New entries and full exits are unaffected.
  - **Minimum holding period:** default 5 days. A position opened fewer than N days ago is not sold or trimmed, including full exits. Stop-loss exits use a separate path and are never held back.
- The rules apply in `execute_rebalance` only when the portfolio is opted in. That covers the weekday rebalance, the crypto-only rebalance and the opening allocation.
- When churn control keeps a position the AI wanted to reduce, the planned buys are capped to the cash actually available, so a held-back sell can never overspend the portfolio.
- Orders held back by churn control are recorded on the run (ticker, side, rule, notional) and shown on the run detail page. They do not count as failed orders, so a run that only had holds stays "succeeded".
- Build form: a "Reduce churn" checkbox, **ticked by default**, that reveals the three values.
- Portfolio detail page: shows the current churn-control setting and lets the owner (trader role) switch it on or off and change the values at any time. Changes apply from the next rebalance.
- New endpoint `PUT /api/v1/paper-trading/sessions/{id}/churn-control`.
- New migration with four columns on `paper_trading_sessions`. Existing portfolios start **opted out**, and the values get the defaults.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `ai-paper-trading`: adds the churn-control opt-in (build, persistence and read), the edit endpoint, the three rebalance rules with the cash cap, and the recording of held orders on the run.
- `app-shell`: adds the build-form "Reduce churn" control, the detail-page churn-control display and editor, and a "Held by churn control" card on the run detail page.

## Impact

- **Backend:**
  - `ai_portfolio/executor.py`: `execute_rebalance` gains `churn` and `opened_at` parameters, a post-planning churn filter, a buy cap and a `churn_holds` attribute.
  - `ai_portfolio/flows/rebalance.py`: passes the settings and `opened_at`, and records holds in `run_stats`.
  - `ai_portfolio/_helpers.py`: `_build_run_stats`.
  - `ai_portfolio/params.py`, `ai_portfolio/flows/build.py` and `api/routers/ai_portfolio.py`: carry the opt-in through the build.
  - `paper_trading/models.py` and `paper_trading/service.py`: four new columns, `create_session` and a new `change_session_churn_control`.
  - `ai_portfolio/models.py`: a `churn_holds` property on `AIPortfolioEvent`.
  - `api/schemas.py`: build request, session read, edit request and event read.
  - `api/routers/paper_trading.py`: the new endpoint.
- **Migration:** new revision on top of head `d5f7b9c1e3a4`. It is additive: one boolean with `server_default false` and three value columns with server defaults.
- **Frontend:**
  - `types/api.ts`
  - `api/paperTrading.ts`: new hook.
  - `pages/portfolios/BuildAIPortfolioCard.tsx`
  - `pages/paper-trading/PaperTradingSessionPage.tsx`
  - `pages/runs/RunDetailPage.tsx`
- **Unchanged:** stop-loss, strategy bots and orchestrators. Portfolios that are not opted in behave exactly as before.
