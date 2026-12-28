# Tasks

## 1. Decision

- [x] 1.1 Record the QA run, its six checks and the user's final decision in `design.md`. Verify: the
  user has confirmed the change in writing; otherwise stop here and drop it.

## 2. Backend: portfolio type

- [x] 2.1 Make `model` optional with one migration whose downgrade refuses while rules-based sessions
  exist. Verify: upgrade, downgrade and upgrade on a scratch database, never the dev one; the
  refusal is tested; existing rows are unchanged.
- [x] 2.2 Add the strategy keys `technical_rules` and `ranking_rules`, their rule variants and the set of
  managed keys, and use it in all eight places. Verify: for both keys one test runs snapshots, stop-loss, savings plan, scheduled rebalance and closing on a
  rules-based session; the existing AI tests pass unchanged.
- [x] 2.3 Handle sessions without a model in key checks, model change and migration, scope change,
  dashboard and API schemas. Verify: tests for each, including an owner without an AI key.
- [x] 2.4 Add `RULES_PORTFOLIOS_ENABLED` (default off, always off with live money) and report it in the
  environment status. Verify: tests for unset, on with paper money and on with live money.

## 3. Backend: build and rebalance

- [x] 3.1 Add the build endpoint, its request schema and the build parameters. Verify: API tests for
  404 while switched off, defaults, both rule versions, minimum capital, unknown AI fields, missing Alpaca keys, and an old stored request that
  still builds an AI portfolio.
- [x] 3.2 Load the closes for the rules and check that enough stocks can be ranked. Verify: tests
  with the stub source for a split, a failed load and too few stocks, each without any order.
- [x] 3.3 Add the rules branch to the rebalance flow. Verify: tests for the first purchases, a month in
  which nothing passes, a kept, a sold and a stopped stock, a portfolio without indicators, no AI call, no added asset, and due once a month.
- [x] 3.4 Store ranking, indicator values, last close day, weights and reasons with the run and return them in the run
  detail. Verify: API tests for a sale because of a broken trend and one because of the rank.
- [x] 3.5 Compare live and backtest. Verify: on the same bars and holdings, both give the same target
  weights and the same planned orders, for both rule versions.
- [x] 3.6 Keep existing rules-based portfolios managed after the switch is turned off. Verify: with the
  switch off, a test values, rebalances and closes one.

## 4. Frontend

- [x] 4.1 Update types and API hooks for the optional model and the new build request. Verify: hook tests
  and `npx tsc -p tsconfig.app.json --noEmit`, apart from the known axios-mock errors.
- [x] 4.2 Add the creation dialog with the choice and the rules-based form. Verify: tests for the
  dialog without a choice while switched off, AI preselected, the experiment note, choosing rules and their version, defaults, minimum capital and the sent request.
- [x] 4.3 Label portfolios in lists and hide AI-only parts in the detail view, and give rules-based
  portfolios their own badge on the dashboard. Verify: tests for a session of each rule version and an
  AI session, the badges, the AI cost breakdown and the holdings overlap.
- [x] 4.4 Show ranking, indicators and reasons on the run page. Verify: tests for a bought, kept and sold stock,
  and an unchanged AI run.

## 5. Documentation

- [x] 5.1 Describe the kinds of portfolio, both rule versions, the timing and the limits in `README.md`, and the
  switch in `README.md`, `.env.example`, `docker-compose.yml` and `docs/environments.md` (QA on, PRD off).
  Verify: the documented names and numbers match the code.

## 6. Integration checks

- [x] 6.1 Run backend `ruff`, `mypy` and `pytest`, and the frontend tests and type check. Verify: all
  pass, apart from the known axios-mock type errors.
- [x] 6.2 In a local stack with stub data, build an AI portfolio and one of each rule version in the browser, rebalance
  them, open their runs and close them. Verify: all steps work; the containers started for this are removed.
- [ ] 6.3 In QA (by the user), turn the switch on, build one portfolio of each rule version and check their first
  rebalance. Verify: at most 10% of the ranked stocks are bought; with indicators each passes both checks
  and the rest is in cash; the values match the closes of the day before.

## Workflow follow-up

- Sync the specs and archive the change after 6.3.
- Compare the two rules-based portfolios with an AI portfolio after a few months of paper trading, then
  decide whether to keep or remove the experiment.
