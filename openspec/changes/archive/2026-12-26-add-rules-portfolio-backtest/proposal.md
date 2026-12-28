# Proposal

## Why

The bot backtests gave no evidence that any of the 21 presets earns money after costs, and an AI
portfolio cannot be tested on the past, because the model may already know what happened. Portfolios
without AI need one exact set of rules that decides from technical indicators what to trade. Such
rules can be tested. This change defines them and tests them on Cadence's own stocks before any
portfolio uses them.

## What Changes

- New **portfolio rules**, applied once a month as plain code without AI:
  - **Rank** all eligible stocks by their return over the past year without the latest month.
  - **Sell** a held stock when its long-term trend breaks (close > SMA200, SMA50 > SMA200, SMA200 not
    falling) or when it drops out of the best 20%. **Keep** it otherwise.
  - **Buy** the best-ranked stocks within the best 20% that pass the long-term trend and the buying
    confirmation (MACD histogram > 0, RSI14 > 50, higher than 120 days ago).
  - **Hold** up to 10% of the ranked stocks in equal weights. Positions without a suitable stock stay
    in cash.
- New **portfolio backtest** in the Backtests area: it replays the rules on daily bars for all eligible
  stocks, with trading costs, the live cash reserve and the live churn limits.
- Each run always tests the same four fixed variants: the main one, a broader one, one with a shorter
  look-back and one without indicators. The last one shows what the indicators change. The user cannot
  tune them, so no variant can be picked because it looked best.
- Results are compared with SPY and with holding all the same stocks in equal weights.
- Each run states which of six **decision checks** passed. They are fixed before the first run and
  decide whether rules-based portfolios are built (separate change `add-rules-based-portfolios`).
- The report ZIP contains the figures, monthly rankings, orders and daily values.

Not part of this change: live portfolios using the rules, take-profit, stop-loss or trailing stop,
crypto, a market filter, short selling, custom parameters, and dividends.

## Capabilities

### New Capabilities

- `portfolio-rules`: which stocks can be ranked, how they are ranked, which indicators decide when they
  are bought, kept and sold, and the target weights that follow.
- `portfolio-backtests`: replaying the portfolio rules over all eligible stocks, the costs,
  comparisons, figures, decision checks and report.

### Modified Capabilities

- `app-shell`: starting a portfolio backtest and its result page.

## Impact

- **Depends on** `add-bot-backtests` (implemented, not yet archived). Its specs should be synced first.
- **Backend**: new package `cadence/portfolio_rules/` with the pure rules, which reuse
  `cadence/technical_indicators/`; new modules in `cadence/backtests/`; two endpoints under
  `/api/v1/backtests`; the run list also returns portfolio runs. The queue, worker, stored bars, switch, cancel and delete are reused. Bot backtests do not
  change.
- **Database**: one additive migration: a run type on `backtest_runs` and one new table for results.
- **Frontend**: a second start form and one result page in the existing Backtests area.
- **Operations**: no new setting. `BACKTESTS_ENABLED` also covers portfolio runs, so PRD stays off.
- **External**: a few more daily-bar requests to Alpaca. No new dependency.
