# Tasks

## 1. Simulation

- [x] 1.1 Before changing the simulator, add a test that pins the figures and orders of the eight
  existing series on the fixture prices. Verify: it passes on the unchanged code.
- [x] 1.2 Return decision days for a schedule (monthly, weekly, daily). Verify: tests for the first
  decision before the period, a Friday holiday, a week across the turn of the year, and unchanged
  monthly days.
- [x] 1.3 Turn the simulation into one that is advanced day by day, and let all simulations share the
  indicators of a decision day. Verify: the test from 1.1 and the existing simulator and live parity
  tests pass, and a test shows that the indicators are calculated once per day and not kept.
- [x] 1.4 Add the nine series with variant, schedule and slippage. Verify: tests for a trend break in
  mid-month (daily sells the next day, monthly holds), a daily decision without orders, and costs at
  10 bps.

## 2. Storage and worker

- [x] 2.1 Add the migration that lengthens the series column. Verify: upgrade, downgrade and upgrade on
  a scratch database, and no difference between models and migrations.
- [x] 2.2 Run all series in one pass in the worker and store them, with rankings for the monthly variants
  only. Verify: worker tests for the stored series, the progress text, and cancelling during the pass.
- [x] 2.3 Measure run time and peak memory of the worker with 130 stub stocks over the default period.
  Verify: both are recorded in `design.md`, and the memory does not grow with the number of days.
  Result: indicators are not kept, but memory still rises by about 7 MB per half-year, mostly for the
  results that wait to be stored (see `design.md`).

## 3. Result and report

- [x] 3.1 Add `schedules` to the result of a portfolio run and keep `series` at its eight entries. Verify:
  API tests for a new run, for a run without the new series (empty list), and for unchanged checks.
- [x] 3.2 Add the comparison and its note to `report.md`, the new series to `figures.csv`,
  `daily_values.csv` and `orders.csv`, and the hint that rankings are monthly. Verify: report tests for
  a new and an older run.
- [x] 3.3 Describe the schedules, the condition for considering another one, the longer run time and the
  report files in `README.md` and `docs/environments.md`. Verify: names and numbers match the code.

## 4. Frontend

- [x] 4.1 Add the type and the comparison card with its note. Verify: tests for the six rows with their
  figures, the note, an older run without the card, and unchanged other tables and chart.
- [x] 4.2 Name the three schedules in the start form. Verify: a test for the text and for no schedule
  field.

## 5. Integration checks

- [x] 5.1 Run backend `ruff`, `mypy` and `pytest`, and frontend tests and
  `npx tsc -p tsconfig.app.json --noEmit`. Verify: all pass, apart from the known axios-mock type errors.
- [x] 5.2 In a local stack with stub data, start, follow, cancel, open and download a run in the browser,
  and open a run made before this change. Verify: all steps work; the containers started for this are
  removed.
- [ ] 5.3 In QA (by the user), run one portfolio backtest with default settings. Verify: the comparison,
  the run time and whether a schedule meets the condition are recorded in `design.md`.

## Workflow follow-up

- Sync the specs after those of `add-bot-backtests`, `add-rules-portfolio-backtest` and
  `add-rules-based-portfolios`, then archive.
- Decide from the recorded comparison whether rules-based portfolios get a schedule choice (separate
  change).
