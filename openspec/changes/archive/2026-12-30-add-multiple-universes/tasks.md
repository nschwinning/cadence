# Tasks

## 1. Lists and universes in the database

- [x] 1.1 Define the two universes as constants (index, sources, limits, benchmark, fund); verify with tests for the target ranges and the unknown universe.
- [x] 1.2 Add the migration for `asset_lists`, the universe columns and the target keys; verify on a scratch database with universe, watchlist, pinned, marked and crypto assets that every row is carried over, that an upgrade after a downgrade gives the same data, and that the downgrade is refused with MidCap stocks or portfolios.
- [x] 1.3 Replace the three asset columns in the models and add the shared functions "assets of a list" (with crypto) and "lists of a portfolio"; verify with tests for one, two and no list.
- [x] 1.4 Move every reader of the old columns to these functions; verify that `mypy` passes without them and that all existing tests pass with their expectations unchanged except for the renamed fields.

## 2. Assets API

- [x] 2.1 Report `lists`, filter by universe, and add to a universe, also for a stored stock; verify with one test per scenario of the added `assets` requirements.
- [x] 2.2 End one membership when deleting with a list; verify with tests for the last list, another list, a list the stock is not in, and no list.
- [x] 2.3 Pin per universe; verify that a pin in one universe has no effect in the other or on the watchlist.
- [x] 2.4 Keep one AI evaluation per universe with its own prompt and fingerprint; verify that a change in one universe does not outdate the other, and the 409 for a universe without stocks.
- [x] 2.5 Give recommendation runs a universe; verify with tests for exclusions, the target of the other universe, and runs from before the change.
- [x] 2.6 Add `GET /universes`; verify the numbers with stocks in both universes, marked stocks and crypto.

## 3. Monthly update per universe

- [x] 3.1 Load the lists of the MidCap 400, with the company key for a missing CIK and error texts that name the right source; verify with small saved samples and once by hand against the real sources.
- [x] 3.2 Plan per universe with its own limits; verify the sector shares for 55, 100 and 300 MidCap stocks against numbers worked out by hand, and that no share exceeds the sector.
- [x] 3.3 Carry out an update per universe, also with candidates that are already stored; verify that an ineligible candidate from another list is not deleted and that a MidCap update leaves the watchlist alone.
- [x] 3.4 Take the universe in target, preview, list and detail endpoints; verify with tests for both universes, 403 and 422.
- [x] 3.5 Run one due update per job run, S&P 500 first; verify with fixed dates for both due, one failed, one without a target, and a stuck update.
- [x] 3.6 Name the universe in notifications and records; verify the texts.

## 4. Selling and removing

- [x] 4.1 Sell a marked stock only in portfolios whose lists do not keep it; verify with one test per scenario of "Which portfolios sell a removed stock".
- [x] 4.2 End the membership and delete the asset only after its last list and last holding; verify with one test per scenario of "End of a removal" and with an open order and a running rebalance.
- [x] 4.3 Handle a watchlist stock that joins the S&P 500; verify with an S&P 500 portfolio, a MidCap portfolio with and without the watchlist, and no holder.
- [x] 4.4 Refer the size and the candidates of the watchlist update to the S&P 500; verify that a full MidCap universe changes neither.
- [x] 4.5 Count the holders in both previews by the same rule as the sale; verify that the preview and the sales of the same update match.

## 5. Portfolios

- [x] 5.1 Accept, freeze and report the universe when building AI and rules-based portfolios; verify with tests for the default, an unknown universe, an empty universe, and a crypto-only portfolio.
- [x] 5.2 Use the lists of the portfolio in both kinds of rebalance; verify that no stock of the other universe is a candidate, that a stock in two lists is one candidate, and that crypto stays available.
- [x] 5.3 Add discovered stocks to the portfolio's universe; verify with tests for a new stock, a stored stock, and a universe with a target.
- [x] 5.4 Keep prices, stop-loss, closing and sector names working for stocks of every list; verify with a MidCap holding in each.
- [x] 5.5 Add the S&P MidCap 400 benchmark; verify with the catalog test and once by hand that its prices load.

## 6. Bots, backtests and dashboard

- [x] 6.1 Let bots and bot backtests name one universe for "all stocks" and use single stocks of every universe; verify with tests for both, for existing bots, and for an empty universe.
- [x] 6.2 Keep bot orchestrators on the S&P 500; verify that no MidCap stock appears in their briefing or is accepted from their answer.
- [x] 6.3 Check with the QA keys that MDY has prices for every period the form allows; if not, stop and suggest a change to the specification.
- [x] 6.4 Run portfolio backtests on one universe and compare MidCap runs with MDY in results, checks and report; verify with tests for both universes, an old run, and fewer than 30 stocks.
- [x] 6.5 Return one balance summary per universe and take the performers over both; verify with a stock in two lists.

## 7. Frontend: Assets, Watchlist and Runs

- [x] 7.1 Add the universe switch to the Assets page, kept in the address; verify with tests for every section, a reload, and the way back from a detail page.
- [x] 7.2 Show the empty universe without requesting an evaluation; verify with a test.
- [x] 7.3 Remove from the shown universe with the right message, and show lists and pins on the detail page; verify with tests for one and two lists.
- [x] 7.4 Name the S&P 500 as the reference index on the Watchlist page and mark stocks that are also in the MidCap universe; verify with tests with and without a target.
- [x] 7.5 Name the universe of an update in the Runs view and its detail page; verify with a test for both universes.
- [x] 7.6 Update the watchlist once more after each successful update of the S&P 500 universe and say so on the Watchlist page; verify with tests for the same day, a later day, a failed update and the MidCap universe.

## 8. Frontend: forms, portfolios, bots and dashboard

- [x] 8.1 Add the universe choice with the suggested benchmark to both build forms; verify with tests for the request, an empty universe, crypto only, and a benchmark the user chose before.
- [x] 8.2 Add the reference index text next to every watchlist option, with the addition for the MidCap universe; verify with a test per form.
- [x] 8.3 Show the universe in portfolio lists and details; verify with tests for AI, rules-based and crypto-only portfolios.
- [x] 8.4 Add the universe choice to the bot form and both backtest forms; verify the requests and the disabled universe with fewer than 30 stocks.
- [x] 8.5 Show one balance summary per universe on the dashboard; verify with one and two filled universes.

## 9. Overall checks

- [x] 9.1 Describe both universes, the reference index of the watchlist and the order of the updates in the README and `docs/environments.md`; verify that names, ranges and times match the code.
- [x] 9.2 Run `ruff check`, `mypy`, all backend tests, the frontend type check and all frontend tests; verify that nothing new fails.
- [x] 9.3 On a scratch database with the real index lists, fill the MidCap universe with the target 55, note how long the update takes, build one portfolio per universe with the watchlist, move a watchlist stock to the S&P 500, and check sales, Assets, Watchlist, Runs, forms and dashboard in the browser, also at 390 px width; remove the database and containers afterwards.
