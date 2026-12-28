# Tasks

## 1. Backend

- [x] 1.1 Accept `rebalance_cadence` (default monthly) in the rules build request, pass it to the build,
  and set the default minimum holding period of rules-based portfolios to 0 days. Verify: API tests for
  each schedule in the session read model, the default, an unknown value (422), and the stored holding
  period.
- [x] 1.2 Test the schedules through the scheduled rebalance. Verify: tests for daily on two trading days,
  weekly within a week and after a Monday holiday, unchanged monthly behaviour, and a daily portfolio
  skipped by the weekend crypto rebalance.
- [x] 1.3 Test that a daily portfolio with default churn settings sells a stock that loses its trend the
  day after it was bought. Verify: the test fails with a holding period of 5 days and passes with 0.
- [x] 1.4 Extend the live parity test to weekly and daily decisions with the default churn settings.
  Verify: live orders match the simulated ones for both rule versions.

## 2. Frontend

- [x] 2.1 Add the schedule choice with monthly preselected to the rules form, state the chosen schedule
  in the rules description, and start with a holding period of 0 days. Verify: tests for the default
  request, a daily request, the changed description, and the unchanged 5 days in the AI form.
- [x] 2.2 Rename the choice to "Technical rules", remove "once a month" from its hint and remove the amber
  note. Verify: a test that the dialog shows no note and no "experiment".
- [x] 2.3 Check the form's two sentences about the backtest of the rule versions against the QA report
  for all three schedules. Verify: each sentence holds for every schedule or is corrected.

## 3. Texts and specs

- [x] 3.1 Update `README.md` (feature list, table, timing, holding period, backtest result, and the
  sentence that live portfolios trade monthly), `docs/environments.md`, `.env.example` and the comment in
  `config.py`. Verify: a search for "experiment" finds nothing about rules-based portfolios outside
  `openspec/changes`.
- [x] 3.2 In `add-rules-based-portfolios`, correct the Purpose of `rules-based-portfolios` and the
  scenario title "QA with the experiment". Verify: `openspec validate` passes for both changes.

## 4. Integration checks

- [x] 4.1 Run backend `ruff`, `mypy` and `pytest`, and frontend tests and
  `npx tsc -p tsconfig.app.json --noEmit`. Verify: all pass.
- [x] 4.2 In a local stack with stub data, build a daily, a weekly and a monthly rules-based portfolio in
  the browser and trigger the scheduled rebalance twice. Verify: all three trade the first time, only the
  daily one runs the second time, and each detail page shows its schedule; the containers started for this
  are removed.

## Workflow follow-up

- Sync the specs after those of `add-rules-based-portfolios` and
  `add-rebalance-frequency-to-portfolio-backtest`, then archive.
