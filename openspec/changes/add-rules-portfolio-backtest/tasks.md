# Tasks

## 1. Portfolio rules

- [x] 1.1 Add `cadence/portfolio_rules/` with the parameters, the four variants, ranking, both indicator
  checks through `compute_snapshot`, selling, buying, target weights and reasons as a pure function.
  Verify: tests for every scenario in `specs/portfolio-rules/spec.md`, and one test that pins the
  indicator periods and thresholds.
- [x] 1.2 Add a look-ahead test and a repeatability test. Verify: changing closes after the decision
  day changes nothing, closes before the 258-day window change nothing, and the order of
  the input stocks does not matter.

## 2. Simulation

- [x] 2.1 Write the monthly simulator: decisions at the month's last close, fills at the next open,
  sales before purchases, costs, cash reserve, drift band, minimum trade, skipped orders. Verify:
  hand-calculated tests for each matching scenario, including a price gap in a held stock
  and a month in which nothing passes.
- [x] 2.2 Add a parity test against the order plan of `AIPortfolioExecutor` with the stub broker.
  Verify: same stocks, sides and quantities for an opening, an adjustment and an exit.
- [x] 2.3 Add the equal-weight and SPY comparisons and the 10 bps simulations. Verify: tests for a
  stock that becomes rankable later and for equal start, capital and costs.
- [x] 2.4 Add the figures and the six decision checks. Verify: hand-calculated tests for figures, the
  cash share, a partial year and both halves, and one passed and one failed case per check.

## 3. Runs and API

- [x] 3.1 Add `kind` and the results table with one migration. Verify: upgrade, downgrade and upgrade
  on a scratch database, never the dev one; existing runs read as bot runs; no model drift.
- [x] 3.2 Add the settings document, validation and start in the service. Verify: a test for every
  rejection, the default values and the stored stock list.
- [x] 3.3 Let the worker process portfolio runs with progress and cancel. Verify: a test runs the real
  worker with stub bars; the existing bot-run tests pass unchanged.
- [x] 3.4 Add the two endpoints and the run type in the shared list. Verify: API tests for start,
  read, mixed list, switch off, missing keys, another user and the wrong run type.
- [x] 3.5 Add the report ZIP. Verify: tests compare its rows with the stored orders and rankings, and
  check the limits text, 409 for an unfinished run, and that no key or user name appears.

## 4. Frontend

- [x] 4.1 Add types and API hooks with the run type as a discriminated union. Verify: hook tests,
  including polling that stops when the run has ended.
- [x] 4.2 Add the type choice, the portfolio start form and the type in the run list. Verify: tests for
  default values, a rejection with kept entries and a mixed list.
- [x] 4.3 Add the result page with checks, effect of the indicators, tables, chart, limits and download.
  Verify: tests for passed and failed checks, the note for changed settings, the chart series, and a running and a failed run.

## 5. Documentation

- [x] 5.1 Describe the rules, the checks, the limits and the report files in `README.md` and
  `docs/environments.md`. Verify: the documented names and numbers match the code.

## 6. Integration checks

- [x] 6.1 Run backend `ruff`, `mypy` and `pytest`, and frontend tests and
  `npx tsc -p tsconfig.app.json --noEmit`. Verify: all pass, apart from the known axios-mock type errors.
- [x] 6.2 In a local stack with stub data, start, follow, cancel, open and download a portfolio run in
  the browser and open an existing bot run. Verify: all steps work; the containers started for this
  are removed.
- [x] 6.3 In QA (by the user), run one portfolio backtest with default settings. Verify: the six checks,
  the main figures, the effect of the indicators and the run time are recorded in `design.md` of `add-rules-based-portfolios`.

## Workflow follow-up

- Sync the specs after those of `add-bot-backtests`, then archive. This does not depend on the result.
- Decide about `add-rules-based-portfolios` from the recorded checks.
