# Tasks

## 1. Index lists and sectors

- [x] 1.1 Skip entries that are not stocks in the holdings files; verify with a file that contains a future, a leftover right, cash and `BRK.B`, and that the S&P 500 and S&P MidCap 400 tests still pass.
- [x] 1.2 Give each list its name and date and let the checks and messages use them; verify the messages for a list that is too old, too short or too different, for both kinds of source.
- [x] 1.3 Load the S&P SmallCap 600 from the three fund files, with the company from the security number; verify the scenarios of "Providers of the index lists" and that UA and UAA count as one company.
- [x] 1.4 Take the sector from the public list and translate the market data provider's sector for missing stocks; verify every scenario of both sector requirements, the limits of 100 and 10, and that every sector of the provider has a translation.

## 2. The universe in the backend

- [x] 2.1 Add the benchmark S&P SmallCap 600 (`^SP600`); verify the catalog, a price import and that a portfolio stores and reads it.
- [x] 2.2 Add the universe with its list, limits and target setting; verify `GET /universes`, the range 55 to 300, pins, and adding and removing a stock.
- [x] 2.3 Run the preview, the update and the job for the new universe; verify a complete update from fund files to stored stocks, three job runs for three due universes, and that a watchlist stock stays where it is.
- [x] 2.4 Verify that AI portfolios, rules-based portfolios and bots buy only from the new universe when it is chosen, that a removed stock is sold, and that orchestrators stay on the S&P 500.
- [x] 2.5 Return the new universe in the dashboard summaries and metrics; verify the order and numbers with four filled universes.
- [x] 2.6 Update the README and `docs/environments.md` with range, sources, update order and the rollback note; verify that no text says that there are only two stock universes.

## 3. Backtests

- [x] 3.1 Separate the comparison fund from the list's fund and use IJR for the new universe; verify the comparison, the checks and the report of a run, and that S&P 500 and S&P MidCap 400 runs still use SPY and MDY.
- [x] 3.2 Add IJR to `check_price_history.py` and to the README section on backtests; verify that the script names it.

## 4. App

- [x] 4.1 Add the universe to the types, names, build forms and backtest form; verify its description, the suggested benchmark, the disabled state while it is empty and the comparison with IJR.
- [x] 4.2 Show it on the Assets page, on the dashboard, under Runs and in portfolio views; verify the switch, the empty state, the page address and one summary per universe.
- [x] 4.3 Give the preview a time limit of 60 seconds; verify that only this request uses it.

## 5. Checks of the whole change

- [x] 5.1 Run `ruff`, `mypy`, all backend tests, the frontend typecheck and all frontend tests; verify that everything passes.
- [x] 5.2 Load the real lists with a script outside the repository; verify the number of stocks, the sector shares for a target of 150 and the duration of a preview.
- [x] 5.3 Try a preview, an update and the forms in a browser with a scratch database, on desktop and phone width; verify that all four universes are readable.
- [x] 5.4 Start the version of `release/2026.22` on a scratch database that the new version used without a target; verify that dashboard, assets and portfolios load.
