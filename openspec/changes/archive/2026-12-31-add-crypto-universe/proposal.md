# Proposal

## Why

Crypto belongs to no list today and is therefore shown, counted and evaluated in every stock universe. With
two universes, the same coins appear twice, blur the figures of an index they are not part of, and even
raise the target size of the watchlist (20% of 156 stocks and 4 coins gives 32 instead of 31). Crypto gets
its own universe, so that each stock universe contains only stocks of its index.

## What Changes

- The Assets page offers a third universe, "Crypto", with its own list, AI evaluation and recommendations.
  It follows no index and therefore has no target and no monthly update. Coins are added by hand or through
  "Recommend assets", which suggests only crypto there.
- The S&P 500 and S&P MidCap 400 universes show, count, evaluate and recommend only stocks. The category
  chart, filter and column disappear from the Assets page, because every universe has only one category.
- **BREAKING (API):** a ticker can be added only to a universe that fits it. Crypto needs the Crypto
  universe, and a recommendation run can no longer ask a stock universe for crypto.
- AI portfolios keep the choice of stocks, crypto or both. With both, a portfolio uses its stock universe
  and the Crypto universe. Existing portfolios keep trading exactly as before.
- The watchlist target counts only the stocks of the S&P 500 universe.
- The dashboard shows a separate summary for crypto. The figure for the largest category is removed.
- Rules-based portfolios, bots, orchestrators and backtests stay unchanged. They use stocks only.

## Capabilities

### New Capabilities

None. The Crypto universe extends `stock-universes`.

### Modified Capabilities

- `stock-universes`: Crypto becomes a third universe without an index; crypto no longer belongs to every
  universe; AI portfolios use it in addition to their stock universe.
- `assets`: adding, listing, classifying and evaluating assets by universe treats crypto as its own universe.
- `asset-recommendations`: the universe of a run decides whether it suggests stocks or crypto.
- `ai-paper-trading`: candidates and newly discovered crypto come from and join the Crypto universe.
- `watchlist-updates`: the target size counts stocks only.
- `universe-updates`: targets and indexes exist only for the stock universes.
- `dashboard`: one summary for crypto; no largest category.
- `app-shell`: Crypto on the Assets page, in portfolio views and on the dashboard.

## Impact

- **Database:** one migration that puts every existing crypto asset into the Crypto universe. No table or
  column changes.
- **Backend:** `assets` (lists, adding, evaluation), `recommendations`, `ai_portfolio` (lists of a portfolio,
  discovery), `universe` (reading the universes), `dashboard`, and their API schemas.
- **Frontend:** Assets page, asset detail page, dashboard, AI build form, portfolio list and detail.
- **AI cost:** one evaluation of the Crypto universe when it is opened for the first time, and one new
  evaluation of the S&P 500 universe when a user refreshes it, because it becomes outdated once.
- **Order:** builds on `add-multiple-universes` (archived on 2026-12-30). Planned for
  `release/2026.22`; it does not hold up `release/2026.21`.
