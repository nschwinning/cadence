# Proposal

## Why

Rules-based portfolios trade once a month, because only that schedule was backtested. AI portfolios
also offer daily and weekly rebalancing. Before rules-based portfolios can offer the same choice, the
backtest has to show what trading more often would have changed, and at what cost.

## What Changes

- Every portfolio backtest also simulates **weekly** and **daily** rebalancing, for both versions that
  can be used live: with indicators (the main variant) and without indicators.
- A new **schedule comparison** shows monthly, weekly and daily next to each other for both versions:
  return, drawdown, both halves of the period, turnover, orders and costs.
- Each of the six rows also shows the return at **10 bps slippage**, because costs hurt most when
  trading often.
- The report ZIP contains the comparison, and the orders and daily values of the new simulations.
- The four variants, the comparisons with equal weights and SPY, and the six decision checks stay
  monthly and unchanged. The user cannot choose a schedule for a run, and none is marked as best.
- Runs take longer, because the indicators are calculated for about 2,500 days instead of about 120.

Not part of this change: a schedule choice for live rules-based portfolios, weekly or daily versions
of the broader and shorter look-back variants, other schedules, and changed rules or trading limits.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `portfolio-backtests`: weekly and daily simulations, their comparison and their place in the report.
- `app-shell`: the schedule comparison on the result page and its mention in the start form.

## Impact

- **Depends on** `add-rules-portfolio-backtest` (implemented, not yet archived), which adds
  `portfolio-backtests` to the main specs. Sync order: `add-bot-backtests`,
  `add-rules-portfolio-backtest`, `add-rules-based-portfolios`, then this change.
- **Backend**: `cadence/backtests/` only. The portfolio rules and live portfolios do not change.
- **Database**: one migration that lengthens a text column. Stored runs stay readable; they show no
  schedule comparison.
- **API**: the result of a portfolio run gets one additional list.
- **Frontend**: one new card on the result page and one sentence in the start form.
- **Operations**: a portfolio run blocks the backtest queue for longer. No new setting or dependency.
