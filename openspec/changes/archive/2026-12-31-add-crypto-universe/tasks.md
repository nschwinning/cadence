# Tasks

## 1. Crypto as a list

- [x] 1.1 Add the `crypto` list, the `AssetUniverse` type and the two constants for universe lists, and remove the special case from `in_lists` and `is_kept`; verify with tests for a coin and a stock in each list.
- [x] 1.2 Add the migration; verify on a scratch database that every coin gets one row and stocks stay unchanged, that the downgrade removes only what the design names, and that an upgrade after a downgrade gives the same data.
- [x] 1.3 Use the right constant in every reader; verify that bots, bot backtests and portfolio backtests still refuse crypto, and that the performers and the unfiltered asset list still contain it.

## 2. Assets and recommendations

- [x] 2.1 Choose the list by category in `add_asset` and accept the Crypto universe in the API; verify with one test per scenario of "Adding an asset to a universe", and that a refused asset is not stored.
- [x] 2.2 Filter by and remove from the Crypto universe; verify that a removed coin is deleted and that pins and targets for Crypto give 422.
- [x] 2.3 Return the Crypto entry in `GET /universes`; verify order, numbers and the absence of index fields.
- [x] 2.4 Evaluate each universe with its own kind of prompt; verify the prompts of a stock universe and of Crypto, 409 for the empty one, and that a new coin does not outdate a stock evaluation.
- [x] 2.5 Restrict recommendation runs to the category of their universe; verify each scenario of the `asset-recommendations` delta, also with the stub recommender and a run from before the change.

## 3. Portfolios, watchlist and dashboard

- [x] 3.1 Add the Crypto list to `lists_of` for AI portfolios; verify that a mixed, a crypto-only and a stocks-only portfolio have the same candidates as before, that a changed scope takes effect, and that a removal round sells no coin.
- [x] 3.2 Put discovered crypto into the Crypto universe and stocks into the portfolio's universe; verify for both stock universes and for a scope without crypto.
- [x] 3.3 Check the build conditions against the Crypto universe and name the stock universe in the prompt only when the scope includes stocks; verify each scenario of "Building on an empty universe".
- [x] 3.4 Verify the watchlist target with 156 stocks and 4 coins: 20% gives 31, on the page and in an update.
- [x] 3.5 Return the crypto balance and remove the largest category from the overview; verify the numbers and order of the summaries and the metrics of each universe.

## 4. App

- [x] 4.1 Add Crypto to the types, the switch and the page address, and keep it out of every choice of a stock universe; verify that portfolio, bot and backtest forms offer only the two stock universes.
- [x] 4.2 Show the Crypto universe on the Assets page, also when it is empty, and remove the category chart, filter and column; verify with one test per scenario.
- [x] 4.3 Let the "Recommend assets" tile follow the shown universe; verify the request for each universe and the disabled state with a target.
- [x] 4.4 Name the Crypto universe on the asset detail page and when removing a coin; verify the texts.
- [x] 4.5 Show "S&P 500 + Crypto" and "Crypto" in portfolio lists and details, and explain the source of crypto in the AI form; verify for all three scopes and for a rules-based portfolio.
- [x] 4.6 Show the crypto summary on the dashboard without sector figures and without the largest category; verify with and without crypto.

## 5. Documentation and checks

- [x] 5.1 Update the README and `docs/environments.md`; verify that no text says that crypto belongs to every universe.
- [x] 5.2 Run `ruff`, `mypy`, all backend tests, the frontend typecheck and all frontend tests; verify that everything passes.
- [x] 5.3 Try the Assets page, the AI form, a portfolio and the dashboard in a browser, on desktop and phone width; verify all three universes and an empty Crypto universe.
