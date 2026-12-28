# Proposal

## Why

AI portfolios can be rebalanced daily, weekly or monthly. Rules-based portfolios trade monthly only, so
the other schedules cannot be tried with paper money. The app also calls rules-based portfolios an
experiment, although the feature switch already decides where they are available.

## What Changes

- When building a rules-based portfolio, the user chooses **daily, weekly or monthly** rebalancing.
  Monthly is preselected. The choice is fixed after the build, as for AI portfolios.
- The same schedules apply as for AI portfolios: every trading day, the first rebalance of a calendar
  week, or the first rebalance of a calendar month.
- New rules-based portfolios start with a **minimum holding period of 0 days** instead of 5. The
  backtested rules have no such limit, and with daily rebalancing it would delay sales. The user can
  still set one.
- The word **"experiment"** and the warning in the "New portfolio" dialog are removed, also from the
  documentation. Where the switch is on, technical rules are offered like AI.
- The README keeps the backtest result as a plain fact.

Existing rules-based portfolios stay monthly and keep their holding period.

Not part of this change: changing the schedule of an existing portfolio, changed rules, changes to the
backtest or to the stock list, and rules-based portfolios with live money. The switch stays off by
default.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `rules-based-portfolios`: schedule choice, due rules per schedule, default holding period.
- `app-shell`: schedule choice in the form, no experiment note.
- `daily-rebalancing`: updated reference to a renamed requirement, no change in behaviour.

## Impact

- **Depends on** `add-rules-based-portfolios` (implemented, not yet archived), which adds
  `rules-based-portfolios` to the main specs. It is synced after that change and after
  `add-rebalance-frequency-to-portfolio-backtest`.
- **API**: `POST /api/v1/portfolios/rules` accepts an optional `rebalance_cadence`. Requests without it
  still build a monthly portfolio.
- **Backend**: the request schema and the build endpoint. The due check already supports all schedules.
- **Database**: no migration.
- **Frontend**: the "New portfolio" dialog.
- **Operations**: a daily portfolio loads about 13 months of prices on every trading day.
