# Tasks

## 1. Target and storage

- [x] 1.1 Add the migration for `watchlist_updates` and `assets.removal_requested_at` with the models; verify upgrade and downgrade on a scratch database.
- [x] 1.2 Add the target setting (1–50, off, who set it) and the calculation of the target size; verify with tests for 10% of 135 = 14, the minimum of 1, and the range.
- [x] 1.3 Add `GET /watchlist/update` and `PUT /watchlist/target` (admin only), and report on assets whether they are being removed; verify with API tests for 403, 422, turning off, and reading as a viewer.

## 2. Weekly update

- [x] 2.1 Extract the evaluation from `add_asset` and use it to evaluate watchlist stocks again; verify with tests for a turnover failure, an untradable stock, failing only history or market cap, and missing data.
- [x] 2.2 Add the review call to the recommender agent and its stub (removals weakest first, candidates best first, reasons); verify the prompt and the stub with unit tests.
- [x] 2.3 Implement the update (removals, additions, replacements, 90-day block, record, failure); verify with one test per scenario of the requirements on size, replacement, new stocks and failures.
- [x] 2.4 Implement when an update is due (week, holiday, one attempt per day, stuck run); verify with tests on fixed dates.

## 3. Sales and deletion

- [x] 3.1 Move the shared sell step out of the stop-loss; verify that all existing stop-loss tests pass unchanged.
- [x] 3.2 Sell marked stocks per owner and portfolio, with their own trade and run cause; verify with tests for a monthly portfolio, churn control, a rebalance in progress, an unfilled order, missing keys, and one failing portfolio.
- [x] 3.3 Keep marked stocks out of the AI candidates, the AI targets and the rules; verify with a test per flow.
- [x] 3.4 Delete marked stocks that nobody holds; verify with tests for held, unfinished order, running rebalance, and unchanged past trades.

## 4. Job and notifications

- [x] 4.1 Add `POST /watchlist/update-due` and the cron job with its schedule variable in `docker-compose.yml`; verify with tests for the token and a closed market, and with `test_cron_schedule_coverage.py`.
- [x] 4.2 Send the watchlist and the portfolio notifications; verify recipients, texts, and that nothing is sent without a change or without keys.
- [x] 4.3 Describe the target, the schedule and the required platform keys in the README and `docs/environments.md`; verify that names and times match the code.

## 5. Frontend

- [x] 5.1 Add the weekly update card and the mark in the table to the Watchlist page; verify with tests for admin, other user, off, failed update, and the number shown for an entered percentage.
- [x] 5.2 Label trades and runs as "Watchlist removal" on the portfolio page; verify with a test.

## 6. Overall checks

- [x] 6.1 Run `ruff check`, `mypy`, all backend tests, the frontend type check and all frontend tests; verify that nothing new fails.
- [x] 6.2 On the DEV stack with stubs, set a target below the current size, start the job, and check the card, a portfolio's sale and the deletion in the browser; remove the containers afterwards.
