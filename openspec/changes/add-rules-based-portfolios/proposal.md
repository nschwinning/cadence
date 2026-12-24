# Proposal

> **On hold until the portfolio backtest has run.** This change is only implemented if the user
> confirms it from the six decision checks of `add-rules-portfolio-backtest`. If a check fails, the
> default is to drop this change.

## Why

Today every portfolio is managed by AI. Its decisions cannot be tested on the past, cost money per
run, and give no way to tell whether the AI adds anything. A portfolio that follows tested rules on
the same stocks, with the same capital and order handling, is a sound default and a fair yardstick
for the AI portfolios.

## What Changes

- New portfolios are managed either by **technical rules** (preselected) or by **AI** (opt-in). The
  choice is made when the portfolio is built and is fixed afterwards.
- The rules are exactly those of `add-rules-portfolio-backtest`: technical indicators decide what may be
  bought and what must be sold, the past-year return decides which stocks come first, and the rest
  stays in cash. The dialog explains them in plain words.
- Rules-based portfolios hold stocks only, rebalance monthly and need no AI key. They apply the main
  variant of the backtested rules unchanged.
- Existing portfolios stay managed by AI. The AI build form, API and behaviour stay as they are.
- Order handling, churn control, stop-loss, savings plan, benchmarks, charts, notifications and
  closing are reused. The stop-loss is off by default and was not part of the backtest.
- Each rules-based run shows the ranking, the indicators and the reason for every decision.
- AI-only settings (model, signals, risk profile, learning feedback, guardrails, AI cost) are not
  offered for rules-based portfolios.

Not part of this change: switching a portfolio between rules and AI, other rules or parameters, a
trailing stop, crypto for rules-based portfolios, a market filter, short selling, and live money.

## Capabilities

### New Capabilities

- `rules-based-portfolios`: building, rebalancing and recording portfolios that follow the portfolio rules.

### Modified Capabilities

- `ai-paper-trading`: changing the model or the asset scope is refused for rules-based portfolios.
- `daily-rebalancing`: a rebalance request is also valid for rules-based portfolios.
- `app-shell`: choice when creating a portfolio, the rules-based form, labels, and hiding AI-only parts.

## Impact

- **Depends on** `add-rules-portfolio-backtest` for the rules and for the decision.
- **Backend**: a second branch in the rebalance flow, one build endpoint, and shared checks for
  "managed portfolio" in snapshots, stop-loss, closing, savings plans and the scheduled triggers.
- **Database**: one migration that allows a session without an AI model. Existing rows do not change.
- **Frontend**: portfolio creation dialog, session detail, run detail, lists.
- **External**: once a month per rules-based portfolio a few daily-bar requests to Alpaca. No new
  dependency and no new setting.
