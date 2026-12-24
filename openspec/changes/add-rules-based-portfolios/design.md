# Design

## Context

`run_rebalance_event` builds the list of allowed stocks, asks the AI for target weights and hands
them to `AIPortfolioExecutor`, which plans and places the orders. The rules return the same kind of
target weights, so only the middle part differs.

A session's `strategy_key` is `ai_buy_hold` for every portfolio. Eight places compare against that
value: snapshots (2), stop-loss, closing, savings plans, the two scheduled triggers and the manual
rebalance. `model` is required on every session today.

### Backtest result

To be filled in after task 6.3 of `add-rules-portfolio-backtest`: run id, the six checks, main
figures, and the user's decision.

## Goals / Non-Goals

**Goals:**
- Live portfolios follow exactly the rules that were tested.
- No change for existing AI portfolios.

**Non-Goals:**
- A framework for several rule systems. A second one would be a new change with its own backtest.

## Decisions

### A second strategy key marks rules-based portfolios

Rules-based sessions get `strategy_key = "technical_rules"`. A set of managed keys replaces the eight
comparisons. Existing rows then need no change, and stored build requests without the new field stay
AI. *Alternative:* a new column next to `strategy_key`. Rejected, because two fields would describe
the same thing. The risk is a missed comparison, which a test covers (see Risks).

### Separate build endpoint

`POST /portfolios/rules` takes only the options a rules-based portfolio has and rejects unknown fields.
It uses the existing build job and returns the same event as the AI build. *Alternative:* a new field on the AI build request. Rejected: most of its fields
would be invalid for rules, and clients that omit the field would be ambiguous. The default towards
rules is set in the dialog, not in the AI endpoint.

### Rebalance flow

After the allowed stocks are known, the flow branches. For rules it loads the closes, calls
`cadence/portfolio_rules/rules.py` with the main variant and continues at the executor. Prompt, signals,
learning feedback, guardrails and discovery are skipped. Stocks in their waiting period after a stop
are passed as stocks that must not be bought, so they keep their rank.

### Fresh prices from Alpaca instead of `price_history`

`price_history` stores closes as they were when loaded and re-reads only the last 7 days. After a
stock split the older closes stay unadjusted, which would show a 4-for-1 split as a 75% loss and
break every average. The rules therefore loads about 13 months of split-adjusted daily SIP bars through the existing
`HistoricalBars` source at each rebalance. For 130 stocks that is about 35,000 bars or four
requests, once a month. Nothing is stored. *Alternative:* repair `price_history` after splits. That
is worth doing for the other features that use it, but it is a separate fix.

### Session without a model

`model` becomes optional and stays empty for rules-based portfolios. Storing a default model would
show a false fact and pull the portfolio into model retirement. Places that derive the required AI
key from the model ask for the Alpaca keys only when it is empty.

### Timing

The scheduled rebalance at 09:35 ET on the first trading day of a month uses closes up to the day
before. This matches the backtest, which fills at the open. The first purchases can fall in the
middle of a month; the next rebalance is then due in the following month.

## Risks / Trade-offs

- [A missed `strategy_key` comparison silently skips snapshots or the stop-loss] → one test builds a
  rules-based portfolio and runs every scheduled job on it.
- [A passed backtest may still be luck or survivorship bias] → paper trading only; the portfolio is
  compared with its benchmark and with AI portfolios over months.
- [The stop-loss changes the tested behaviour] → off by default, with a note in the form.
- [The rules can trail the market for years and can hold much cash] → stated in the dialog.
- [The AI option "technical-indicator trend strategy" sounds similar] → the dialog calls the new kind
  "Technical rules (no AI)"; the AI option keeps its name and only filters what the AI may buy.
- [Partly loaded prices could distort the ranking] → a rebalance needs 80% rankable stocks, and held
  stocks without prices are kept.

## Migration Plan

1. Deploy after the decision is recorded. The migration makes `paper_trading_sessions.model` optional.
2. Build one rules-based portfolio in QA next to an AI portfolio with the same capital and benchmark.

Rollback: the previous release cannot read sessions without a model. The downgrade stops with a
message while rules-based portfolios exist; the user closes and removes them first.
