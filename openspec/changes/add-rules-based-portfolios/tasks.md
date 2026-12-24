# Tasks

## 1. Decision

- [ ] 1.1 Record the QA run, its six checks and the user's decision in `design.md`. Verify: the user
  has confirmed the change in writing; otherwise stop here and drop it.

## 2. Backend: portfolio type

- [ ] 2.1 Make `model` optional with one migration whose downgrade refuses while rules-based sessions
  exist. Verify: upgrade, downgrade and upgrade on a scratch database, never the dev one; the
  refusal is tested; existing rows are unchanged.
- [ ] 2.2 Add the strategy key `technical_rules` and the set of managed keys, and use it in all eight
  places. Verify: one test runs snapshots, stop-loss, savings plan, scheduled rebalance and closing on a
  rules-based session; the existing AI tests pass unchanged.
- [ ] 2.3 Handle sessions without a model in key checks, model change and migration, scope change,
  dashboard and API schemas. Verify: tests for each, including an owner without an AI key.

## 3. Backend: build and rebalance

- [ ] 3.1 Add the build endpoint, its request schema and the build parameters. Verify: API tests for
  defaults, minimum capital, unknown AI fields, missing Alpaca keys, and an old stored request that
  still builds an AI portfolio.
- [ ] 3.2 Load the closes for the rules and check that enough stocks can be ranked. Verify: tests
  with the stub source for a split, a failed load and too few stocks, each without any order.
- [ ] 3.3 Add the rules branch to the rebalance flow. Verify: tests for the first purchases, a month in
  which nothing passes, a kept, a sold and a stopped stock, no AI call, no added asset, and due once a month.
- [ ] 3.4 Store ranking, indicator values, last close day, weights and reasons with the run and return them in the run
  detail. Verify: API tests for a sale because of a broken trend and one because of the rank.
- [ ] 3.5 Compare live and backtest. Verify: on the same bars and holdings, both give the same target
  weights and the same planned orders.

## 4. Frontend

- [ ] 4.1 Update types and API hooks for the optional model and the new build request. Verify: hook tests
  and `npx tsc -p tsconfig.app.json --noEmit`, apart from the known axios-mock errors.
- [ ] 4.2 Add the creation dialog with the choice and the rules-based form. Verify: tests for the
  preselection, switching to AI, defaults, minimum capital and the sent request.
- [ ] 4.3 Label portfolios in lists and hide AI-only parts in the detail view. Verify: tests for a
  rules-based and an AI session.
- [ ] 4.4 Show ranking, indicators and reasons on the run page. Verify: tests for a bought, kept and sold stock,
  and an unchanged AI run.

## 5. Documentation

- [ ] 5.1 Describe both kinds of portfolio, the rules, the timing and the limits in `README.md`.
  Verify: the documented names and numbers match the code.

## 6. Integration checks

- [ ] 6.1 Run backend `ruff`, `mypy` and `pytest`, and the frontend tests and type check. Verify: all
  pass, apart from the known axios-mock type errors.
- [ ] 6.2 In a local stack with stub data, build both kinds of portfolio in the browser, rebalance
  them, open their runs and close them. Verify: all steps work; the containers started for this are removed.
- [ ] 6.3 In QA (by the user), build a rules-based portfolio and check its first rebalance. Verify: at
  most 10% of the ranked stocks are bought, each passes both checks, the rest is in cash, and the
  values match the closes of the day before.

## Workflow follow-up

- Sync the specs and archive the change after 6.3.
- Compare the rules-based portfolio with an AI portfolio after a few months of paper trading.
