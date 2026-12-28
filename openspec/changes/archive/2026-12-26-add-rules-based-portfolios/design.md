# Design

## Context

`run_rebalance_event` builds the list of allowed stocks, asks the AI for target weights and hands
them to `AIPortfolioExecutor`, which plans and places the orders. The rules return the same kind of
target weights, so only the middle part differs.

A session's `strategy_key` is `ai_buy_hold` for every portfolio. Eight places compare against that
value: snapshots (2), stop-loss, closing, savings plans, the two scheduled triggers and the manual
rebalance. `model` is required on every session today.

### Backtest result

QA run `6aebe3b3-c209-4ae4-b2c9-c0378c78010e` of 2026-12-24 with default settings: 130 stocks,
2017-02-01 to 2026-12-23, SIP prices, run time 4 min 21 s. **4 of 6 checks passed.**

| Check | Result | Values |
|---|---|---|
| 1. More than equal weights | passed | 425.28% against 357.46% |
| 2. More than equal weights in both halves | **not passed** | first 111.41% against 142.07%, second 148.47% against 88.98% |
| 3. More than SPY | passed | 425.28% against 221.67% |
| 4. Drawdown at most 10 points deeper | passed | 40.21% against 34.97% |
| 5. More than equal weights at 10 bps | passed | 407.17% against 355.07% |
| 6. Broader and shorter look-back both ahead | **not passed** | broader 354.98%, shorter 576.57%, against 357.46% |

| Series | Return | Yearly | Drawdown | Volatility | Turnover |
|---|---|---|---|---|---|
| Main | 425.28% | 18.26% | 40.21% | 26.29% | 183.60% |
| Without indicators | 819.35% | 25.14% | 45.89% | 31.09% | 139.02% |
| Equal weights | 357.46% | 16.62% | 34.97% | 18.17% | 37.49% |
| SPY | 221.67% | 12.54% | 34.18% | 18.10% | 2.69% |

Effect of the indicators: 394.07 points less return, 5.68 points less drawdown, 4.79 points less volatility.

Calculated afterwards from the report:
- Main was last behind equal weights on 2025-11-21, so its lead is about a year old.
- Its monthly lead over equal weights averages 0.24 points (t = 0.50, 119 months), which is not
  distinguishable from chance. For the variant without indicators it is 0.80 points (t = 1.44).
- Main trailed the variant without indicators by 0.56 points a month (t = -2.46).

**Decision:** on 2026-12-24 the user confirmed building the rules as a paper-trading experiment in QA,
not as a production feature. Two failed checks would by default have dropped the change. The rules
stay as tested, and both the main variant and the variant without indicators are offered: the
second returned more in the backtest, but with a deeper drawdown and a lead that is not
distinguishable from chance either. Only days nobody has seen yet can tell them apart.

## Goals / Non-Goals

**Goals:**
- Live portfolios follow exactly the rules that were tested.
- No change for existing AI portfolios.

**Non-Goals:**
- Production use. That would need a new decision based on the paper-trading results.
- A framework for several rule systems. The two versions are variants of one tested system; another
  system would be a new change with its own backtest.

## Decisions

### Own switch, never with live money

`RULES_PORTFOLIOS_ENABLED` works like `BACKTESTS_ENABLED`: off by default, reported in the environment
status, and the build endpoint answers 404 while it is off. The feature also counts as off when
`ALPACA_PAPER` is false, so a wrong `.env` in production cannot offer it. *Alternative:* reuse
`BACKTESTS_ENABLED`. Rejected, because placing orders and simulating them should be allowed separately.

The switch only controls building. Existing rules-based portfolios keep being valued, rebalanced and
closable after it is switched off, because otherwise their positions would be left unmanaged. To end
the experiment, the user closes them.

### AI stays preselected

The first plan preselected the rules. After the failed checks the dialog preselects AI and marks the
rules as an experiment.

### Two strategy keys mark rules-based portfolios

Sessions get `strategy_key = "technical_rules"` with indicators and `"ranking_rules"` without. One table
maps each key to its rule variant. A set of managed keys replaces the eight
comparisons. Existing rows then need no change, and stored build requests without the new field stay
AI. *Alternative:* one key plus a new column for the version. Rejected, because the column would mean
nothing for AI portfolios and allow invalid combinations. The risk is a missed comparison, which a test covers (see Risks).

### Separate build endpoint

`POST /portfolios/rules` takes the rule version (`with_indicators` by default) and only the options a
rules-based portfolio has, and rejects unknown fields.
It uses the existing build job and returns the same event as the AI build. *Alternative:* a new field on the AI build request. Rejected: most of its fields
would be invalid for rules, and clients that omit the field would be ambiguous. The preselection
is set in the dialog, not in the AI endpoint.

### Rebalance flow

After the allowed stocks are known, the flow branches. For rules it loads the closes, calls
`cadence/portfolio_rules/rules.py` with the variant of the session's strategy key and continues at the executor. Prompt, signals,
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
- [The rules may be no better than chance, and the backtest is flattered by today's stock list] → paper trading only; the portfolio is
  compared with its benchmark and with AI portfolios over months.
- [The stop-loss changes the tested behaviour] → off by default, with a note in the form.
- [The rules can trail the market for years and can hold much cash] → stated in the dialog.
- [The AI option "technical-indicator trend strategy" sounds similar] → the dialog calls the new kind
  "Technical rules (no AI)"; the AI option keeps its name and only filters what the AI may buy.
- [Partly loaded prices could distort the ranking] → a rebalance needs 80% rankable stocks, and held
  stocks without prices are kept.

## Migration Plan

1. Deploy after the decision is recorded and set `RULES_PORTFOLIOS_ENABLED=true` in QA only. The migration makes `paper_trading_sessions.model` optional.
2. Build one rules-based portfolio of each version in QA next to an AI portfolio with the same capital
   and benchmark.

Rollback: the previous release cannot read sessions without a model. The downgrade stops with a
message while rules-based portfolios exist; the user closes and removes them first.
