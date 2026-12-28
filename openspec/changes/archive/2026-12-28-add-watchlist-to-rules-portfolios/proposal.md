# Proposal

## Why

AI portfolios can include watchlist stocks, rules-based portfolios cannot. Emerging companies on the
watchlist therefore never take part in the ranking, although most of them could be ranked.

## What Changes

- The form for a rules-based portfolio gets the checkbox **"Include watchlist assets"**, as the AI form
  has it. It is off by default and fixed after the build.
- With the option on, the ranking covers the eligible universe stocks **and** the watchlist stocks that
  pass price, daily turnover and market cap. The 5-year history check does not count for watchlist
  stocks, because emerging companies often fail it.
- A watchlist stock with too few prices for the ranking is left out and does not make the rebalance fail.
- The detail page of a rules-based portfolio shows whether the option is on.
- The Watchlist page no longer says that its stocks are never traded.

Existing rules-based portfolios keep trading universe stocks only.

Not part of this change: watchlist stocks in backtests or bots, changing the option after the build, a
repeated check of stored criteria, and the weekly watchlist update (its own change).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `rules-based-portfolios`: optional watchlist stocks, which of them count, and the 80% check.
- `app-shell`: the checkbox in the form and the option on the detail page.
- `assets`: watchlist stocks can be candidates of portfolios that include them.

## Impact

- **API**: `POST /api/v1/portfolios/rules` accepts an optional `include_watchlist` (default `false`).
- **Backend**: the request schema, the build endpoint, the choice of stocks for the live rules.
- **Database**: no migration, the session already stores the option.
- **Frontend**: the rules form, the portfolio detail page, the text on the Watchlist page.
