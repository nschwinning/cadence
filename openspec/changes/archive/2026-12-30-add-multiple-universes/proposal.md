## Why

Cadence has one stock universe, and it follows the S&P 500. Every portfolio picks from the same large
companies, so two portfolios differ only in how they trade, not in what they can buy. The user wants
several universes and wants to choose one for each portfolio.

The second universe follows the S&P MidCap 400. It holds 400 companies with a median value of about
$7 billion, compared with about $44 billion in the S&P 500. The two indexes share no company, and both
have the same 11 sectors and two public lists that can be checked against each other.

## What Changes

- **Several universes.** Each universe follows one index and has its own target, pins, monthly update,
  update history and AI evaluation. The current universe becomes "S&P 500". The new universe "S&P MidCap
  400" starts empty and without a target, so nothing changes until the user sets one.
- **A stock can be in several lists.** The lists are the two universes and the watchlist. A stock is
  deleted only when no list contains it any more.
- **One universe per portfolio.** The user picks it when building an AI or rules-based portfolio, and it
  stays fixed, like the watchlist option. Existing portfolios keep the S&P 500.
- **Selling follows the portfolio's own lists.** A stock removed from a universe is sold only by
  portfolios that have it in none of their own lists.
- **One shared watchlist, with the S&P 500 as its reference index.** Its size stays a percentage of the
  S&P 500 universe, and only stocks that join the S&P 500 leave it. It is updated once more after each
  update of that universe, so that it is filled up again. The app says so on the Watchlist page
  and next to every watchlist option. Portfolios of both universes can include the watchlist.
- **MidCap portfolios sell a watchlist stock that moves to the S&P 500**, because it is then in neither
  of their lists. S&P 500 portfolios keep it.
- **Universe switch on the Assets page.** It drives the charts, the AI evaluation, the monthly update,
  the recommendations and the list. Lists, details and run pages name the universe.
- **Bots and backtests.** Bots may use single stocks of any universe or all stocks of one universe. A
  portfolio backtest runs on one universe, which is stored with the run. MidCap runs are compared with
  the index fund MDY instead of SPY.
- **MidCap benchmark.** "S&P MidCap 400" joins the list of benchmarks, so a MidCap portfolio can be
  compared with its own index.
- **Crypto stays separate.** It belongs to no index, is shown with every universe and can be used by AI
  portfolios of every universe, as today.
- **BREAKING (API):** an asset reports a list of memberships instead of one `membership` value, and
  `is_pinned` and the removal mark move into it. The app is the only client.

Not part of this change: indexes other than these two, universes the user defines, several universes in
one portfolio, changing the universe of an existing portfolio, a second watchlist, and MidCap stocks for
bot orchestrators, which stay on the S&P 500 universe.

## Capabilities

### New Capabilities

- `stock-universes`: the available universes, the lists a stock can belong to, the reference index of the
  watchlist, and the universe of a portfolio.

### Modified Capabilities

- `universe-updates`: target, index, preview, schedule, list checks, removals, notifications and records
  apply per universe.
- `watchlist-updates`: size and reference index refer to the S&P 500 universe; removals respect the other
  lists of a stock.
- `assets`: adding, listing, deleting, pinning and evaluating work per universe.
- `asset-recommendations`: a universe run names its universe.
- `ai-paper-trading`: AI portfolios use the stocks of their universe; new benchmark.
- `rules-based-portfolios`: the build and the rebalance use the portfolio's universe.
- `daily-rebalancing`: candidates come from the portfolio's lists.
- `strategy-bots`: "whole universe" becomes the choice of one universe.
- `bot-backtests`: "whole universe" becomes the choice of one universe.
- `portfolio-backtests`: a run is carried out on one universe.
- `bot-orchestrator`: orchestrators choose from the S&P 500 universe.
- `dashboard`: one balance summary per universe.
- `app-shell`: universe switch, universe choice in the forms, universe names, and reference index notes.

## Impact

- **Database:** a new table for list memberships replaces three columns of `assets`. Universe updates,
  evaluations, recommendation runs, sessions and backtests get a universe column. All existing data is
  assigned to the S&P 500. One migration on top of `c6e8a0b2d4f7`.
- **Backend:** `assets`, `universe`, `watchlist`, `ai_portfolio` (build, rebalance, removal, stop-loss,
  events), `recommendations`, `backtests`, `strategy_bots`, `bot_orchestrator`, `dashboard`,
  `paper_trading` and their routers.
- **Frontend:** Assets, Watchlist, Portfolios, Bots, Backtests, Runs and Dashboard pages.
- **Outside services:** two more index lists per month (Wikipedia and the SPDR MDY fund). No new
  dependency and no new API key.
- **Load:** more stocks mean more daily work for prices, indicators and the price model on the Raspberry
  Pi. AI costs rise only by the evaluation of the second universe and by longer prompts of portfolios
  that use a larger universe.
- **Docs:** `README.md` and `docs/environments.md`.
