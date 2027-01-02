# Proposal

## Why

Cadence offers large and medium-sized US companies, but no small ones. The S&P SmallCap 600 completes the
picture: with it, the three stock universes cover the S&P Composite 1500 without sharing a stock.

## What Changes

- A fourth universe, "S&P SmallCap 600", works like the S&P MidCap 400: own target (55 to 300 stocks), pins,
  monthly update and history. It is empty until an administrator sets a target.
- AI portfolios, rules-based portfolios, trading bots and portfolio backtests can use it. The watchlist and
  the orchestrators stay with the S&P 500.
- Its members come from holdings files of State Street funds: SPSM (whole index) is checked against SLYG and
  SLYV together (its growth and value halves). No new account or key is needed.
- The files contain no sectors. The sector comes from Wikipedia's list of the index, and from the market data
  provider for stocks missing there. Wikipedia never decides whether a stock belongs to the index.
- Entries of fund files that are not stocks, such as futures and leftover rights, are ignored for all indexes.
- The S&P SmallCap 600 becomes a benchmark, and backtests on this universe are compared with the fund IJR.

## Capabilities

### New Capabilities

None. The universe extends `stock-universes` and `universe-updates`.

### Modified Capabilities

- `stock-universes`: a fourth universe and one more list a stock can belong to.
- `universe-updates`: target range, index, lists and sectors of the new universe; order of three updates.
- `ai-paper-trading`: the S&P SmallCap 600 in the benchmark catalog.
- `portfolio-backtests`: IJR as the comparison of a run on the new universe.
- `dashboard`: one more balance summary and one more universe for the metrics.
- `app-shell`: the new universe on the Assets page and in the build forms.

## Impact

- **Database:** no migration. The new values fit into the existing columns.
- **Backend:** `universe` (lists, sectors, limits), `assets` (list names), `platform_settings` (target),
  `paper_trading` (benchmark), `backtests` (comparison fund), and the preview route.
- **Frontend:** types, names and texts of the universes, a longer time limit for the preview.
- **External sources:** three more files from `www.ssga.com`, one more page from `en.wikipedia.org`, and
  currently about 26 market data requests per preview or update. No new host.
- **Running cost:** the daily jobs for prices, indicators and signals grow with the number of stocks.
- **Order:** after `remove-universe-evaluation`, which changes the same requirement for the Assets page.
