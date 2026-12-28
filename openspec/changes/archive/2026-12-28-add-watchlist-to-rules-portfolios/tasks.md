# Tasks

## 1. Backend

- [x] 1.1 Accept `include_watchlist` (default off) in the rules build request and pass it to the build.
  Verify: API tests for the stored option when it is given and when it is not.
- [x] 1.2 Rank the watchlist stocks that pass every criterion except history for a portfolio with the
  option. Verify: tests that a young watchlist stock is bought, that one failing the market cap is not,
  that a universe stock failing the history is not, that a portfolio without the option ignores the
  watchlist, and that a held stock is sold after its removal.
- [x] 1.3 Measure the 80% on universe stocks only. Verify: tests that unrankable watchlist stocks do not
  stop a rebalance, and that missing universe prices stop it although all watchlist stocks can be ranked.
- [x] 1.4 Test that portfolio and bot backtests ignore watchlist stocks. Verify: the stocks of a new
  backtest contain none.

## 2. Frontend

- [x] 2.1 Add the checkbox to the rules form, with a text about which stocks count and that the choice is
  fixed, and mention the watchlist in the rules description while it is on. Verify: tests for the default
  request and for a request with the option.
- [x] 2.2 Show "Watchlist assets" on the detail page of rules-based portfolios. Verify: a test for on and
  off.
- [x] 2.3 Correct the text on the Watchlist page. Verify: a test that it no longer says "never traded".

## 3. Documentation

- [x] 3.1 Describe the option in the part of `README.md` about rules-based portfolios. Verify: the text
  matches the spec.

## 4. Integration checks

- [x] 4.1 Run backend `ruff`, `mypy` and `pytest`, and frontend tests and
  `npx tsc -p tsconfig.app.json --noEmit`. Verify: all pass.
- [x] 4.2 In a local stack with stub data, build one rules-based portfolio with and one without the
  option in the browser and trigger the scheduled rebalance. Verify: only the first one ranks watchlist
  stocks, and both detail pages show the option; the containers started for this are removed.
