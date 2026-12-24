# Tasks

## 1. Check the price history

- [x] 1.1 Write a read-only check, run by the user in the QA backend container, that asks Alpaca for
  the first 5-minute, hourly and daily bars of a few stocks on IEX and SIP. Verify: the earliest dates and the
  response format are recorded in `design.md`, and the default period is adjusted if needed.

## 2. Switch and environment status

- [x] 2.1 Add `BACKTESTS_ENABLED` (default false) and the work limit to `config.py`,
  `docker-compose.yml` and `.env.example`. Verify: a settings test covers default and `true`, and
  `docker compose config` shows the variable on the backend.
- [x] 2.2 Report `backtests_enabled` in `GET /system/environment`. Verify: API tests for on and off.

## 3. Database and historical bars

- [x] 3.1 Add the models and one migration for runs, results, trades, bar days and requested ranges.
  Verify: upgrade, downgrade and upgrade on a scratch database, never the dev one; no model drift.
- [x] 3.2 Add the `HistoricalBars` protocol, the Alpaca loader (paging, split adjustment, feed,
  throttle, wait after 429) and the repeatable stub. Verify: tests with a fake HTTP session for
  paging, parameters and 429.
- [x] 3.3 Store and reuse bars, download only missing days, replace a stock's bars when the split
  check fails, and read month by month. Verify: tests for reuse, a gap, separate feeds, a day
  without trades and a 4-for-1 split.
- [x] 3.4 Leave the bar tables' data out of `scripts/backup-cadence.sh`. Verify: a dump of a scratch
  database with that option restores with empty bar tables and complete run tables.

## 4. Simulation

- [x] 4.1 Write the pure simulator for 5-minute bars: next-open fills, costs, exits before entries,
  `plan_entries` sizing, drawdown stop, regular hours, end of period. Verify: hand-calculated tests
  for each matching spec scenario.
- [x] 4.2 Add take-profit and stop-loss inside hourly and daily bars. Verify: tests for the
  threshold fill, the gap and both thresholds in one bar.
- [x] 4.3 Add a look-ahead test: changing all bars after a moment must not change any decision up to
  it. Verify: it passes for every preset and all three bar sizes.
- [x] 4.4 Add a parity test against `_tick_session` with the stub broker on the same bars. Verify:
  the same entries, exits and reasons in the same order for at least one preset per strategy.
- [x] 4.5 Add the figures, the selection/test split and both buy-and-hold comparisons. Verify:
  hand-calculated tests, including no trades and an open position at the end.

## 5. Runs and API

- [x] 5.1 Add the service: validation, work limit, frozen settings, listing, cancel, delete,
  ownership. Verify: service tests for every rejection and for another user's run.
- [x] 5.2 Add the worker process and the queue with low priority, progress, cancel, failure reason
  and startup reaper. Verify: tests with a fake process launcher, plus one test that runs the real
  worker with the stub bars.
- [x] 5.3 Add schemas and the router with the 404 switch. Verify: API tests for each endpoint, with
  the switch on and off, without keys, and as another user and administrator.
- [x] 5.4 Build the report ZIP. Verify: tests open the ZIP, compare the row counts with the stored
  trades, and check that no key or user name appears and that an unfinished run answers 409.

## 6. Frontend

- [x] 6.1 Add types, API hooks and the report download through the signed-in client. Verify: hook
  tests, including polling that stops when a run has ended.
- [x] 6.2 Add the sidebar entry, the routes and the not-available message. Verify: tests for on, off
  and unknown status.
- [x] 6.3 Add the list with the start form, progress, cancel and delete. Verify: tests for start,
  rejection with kept entries, and delete confirmation.
- [x] 6.4 Add the comparison view with bar-size filter, limits notice and download. Verify: tests
  for ranking, filter and the download being offered only after success.
- [x] 6.5 Add the result view with value chart, summary per stock and paged trades. Verify: tests
  for the chart series, the stock filter and paging.

## 7. Documentation

- [x] 7.1 Describe the area, the switch, the limits and the report files in `README.md` and
  `docs/environments.md` (on in QA, off in PRD), and remove "backtesting" from the out-of-scope line
  in `openspec/config.yaml`. Verify: the documented names match the code.

## 8. Integration checks

- [x] 8.1 Run backend `ruff`, `mypy` and `pytest`, and frontend tests and
  `npx tsc -p tsconfig.app.json --noEmit`. Verify: all pass, apart from the known axios-mock type errors.
- [x] 8.2 In a local stack with stub data, start, follow, cancel, open and download runs in the
  browser, then switch the feature off and check that it disappears. Verify: all steps work; the
  containers started for this are removed.
- [ ] 8.3 In QA (by the user), run one preset on all three bar sizes during market hours. Verify:
  run time and memory are recorded, the bots' 5-minute checks stay on schedule, and the work limit
  is adjusted if needed.

## Workflow follow-up

- Sync the specs and archive the change after 8.3.
- Turn the switch on in QA only.
