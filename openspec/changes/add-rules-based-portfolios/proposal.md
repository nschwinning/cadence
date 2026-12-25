# Proposal

> **Paper-trading experiment, not a production feature.** The backtest passed only 4 of 6 decision
> checks (see `design.md`), so the rules are not proven. The user confirmed on 2026-12-24 to build them
> for QA only, with and without indicators.

## Why

Today every portfolio is managed by AI. Its decisions cannot be tested on the past, cost money per
run, and give no way to tell whether the AI adds anything. A portfolio that follows tested rules on
the same stocks, with the same capital and order handling, is a fair yardstick for the AI portfolios
and shows how the rules do on days nobody has seen yet. The backtest did not confirm the rules, so
this stays an experiment with paper money.

## What Changes

- A new setting `RULES_PORTFOLIOS_ENABLED`, off by default, offers rules-based portfolios. It is
  meant for QA. With live money they are never offered, whatever the setting says.
- While it is on, new portfolios are managed either by **AI** (preselected) or by **technical rules**
  (marked as an experiment). The choice is made when the portfolio is built and is fixed afterwards.
- While it is off, creating a portfolio looks and works as today.
- The rules come in two versions, both unchanged from `add-rules-portfolio-backtest`. The user picks one
  when building, and it is fixed afterwards. The dialog explains both in plain words.
  - **With indicators** (preselected): technical indicators decide what may be bought and what must be
    sold, the past-year return decides which stocks come first, and the rest stays in cash.
  - **Without indicators**: only the ranking by past-year return decides.
- Rules-based portfolios hold stocks only, rebalance monthly and need no AI key.
- Existing portfolios stay managed by AI. The AI build form, API and behaviour stay as they are.
- Order handling, churn control, stop-loss, savings plan, benchmarks, charts, notifications and
  closing are reused. The stop-loss is off by default and was not part of the backtest.
- Each rules-based run shows the ranking, the indicators and the reason for every decision.
- AI-only settings (model, signals, risk profile, learning feedback, guardrails, AI cost) are not
  offered for rules-based portfolios.

Not part of this change: switching a portfolio between rules and AI, other rules or parameters, a
trailing stop, crypto for rules-based portfolios, a market filter, short selling, live money, and
making rules the default.

## Capabilities

### New Capabilities

- `rules-based-portfolios`: building, rebalancing and recording portfolios that follow the portfolio rules.

### Modified Capabilities

- `ai-paper-trading`: changing the model or the asset scope is refused for rules-based portfolios.
- `daily-rebalancing`: a rebalance request is also valid for rules-based portfolios.
- `deployment-environment`: reports whether rules-based portfolios are offered.
- `app-shell`: choice when creating a portfolio, the rules-based form, labels, and hiding AI-only parts.

## Impact

- **Depends on** `add-rules-portfolio-backtest` for the rules and for the decision.
- **Backend**: a second branch in the rebalance flow, one build endpoint, and shared checks for
  "managed portfolio" in snapshots, stop-loss, closing, savings plans and the scheduled triggers.
- **Database**: one migration that allows a session without an AI model. It also runs in production,
  where it has no effect. Existing rows do not change.
- **Frontend**: portfolio creation dialog, session detail, run detail, lists.
- **External**: once a month per rules-based portfolio a few daily-bar requests to Alpaca. No new
  dependency.
- **Configuration**: `RULES_PORTFOLIOS_ENABLED` in `.env.example`, `docker-compose.yml` and the docs.
