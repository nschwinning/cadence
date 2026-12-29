# Tasks

## 1. Storage and settings

- [x] 1.1 Add the migration and models for `universe_updates` and the pin column; verify upgrade and downgrade on a scratch database.
- [x] 1.2 Make the bots' asset reference nullable with `SET NULL` and unique per ticker, in the same migration; verify with tests that a bot trades on after its asset was deleted and holds at most one position after it was added again, and that the downgrade reports deleted assets.
- [x] 1.3 Add the target setting (55–400, off, who set it) and the name of the baseline index with `GET /universe/update` and `PUT /universe/target`; verify with API tests for 403, 422, turning off, and reading as a viewer.
- [x] 1.4 Add `PUT /assets/{id}/pin` and pin stocks added by hand while a target is set; verify with one test per scenario of "Pinned universe stocks".

## 2. Index lists and plan

- [x] 2.1 Read both index lists behind `IndexSource`; verify the parsers with small saved samples, and once by hand against the real sources.
- [x] 2.2 Check the lists (size, age, difference, symbol spelling); verify with one test per limit.
- [x] 2.3 Calculate the sector shares; verify with the targets 55, 100, 130 and 150 against the numbers worked out for the index of 2026-12-28.
- [x] 2.4 Calculate the plan (outside the index, moves, gaps, trimming, pins, share classes); verify with one test per scenario of those requirements.
- [x] 2.5 Add the preview endpoint; verify that it changes nothing, counts the portfolios per stock, and reports unavailable lists.

## 3. Update

- [x] 3.1 Implement the update (add, evaluate, move and mark together, record, failure); verify with tests for a candidate that is not eligible, missing data for one and for all candidates, and that a failure removes and moves nothing.
- [x] 3.2 Implement when an update is due (month, weekend, one attempt per day, stuck run); verify with tests on fixed dates.
- [x] 3.3 Share the selling and deleting with the watchlist and add the cause "universe removal"; verify that the existing watchlist tests pass unchanged and add tests for a monthly portfolio, an unfinished order, a running rebalance, and the target turned off.
- [x] 3.4 Leave stocks being removed out of the rules, new bots, the bot orchestrator and backtests; verify with a test for each.
- [x] 3.5 Add `POST /universe/update-due`, the cron job with its schedule variable in `docker-compose.yml`, and the notifications; verify with tests for the token, a closed market, the recipients and the texts, and with `test_cron_schedule_coverage.py`.
- [x] 3.6 Add the endpoints for the list and for one update; verify order, total and 404.
- [x] 3.7 Describe the baseline index, the target, the schedule and the sources in the README and `docs/environments.md`; verify that names and times match the code.

## 4. Other ways into the lists

- [x] 4.1 Reject universe recommendation runs with stocks and skip AI discovery of stocks while a target is set; verify with tests for stocks, no category, crypto, and the target turned off.
- [x] 4.2 Let rules-based portfolios with the watchlist option rank universe stocks that fail only the history criterion; verify with tests for both kinds of portfolio and for a stock that moved.
- [x] 4.3 Keep index stocks and recently removed universe stocks out of the weekly watchlist update; verify with a test for each and with no universe target.

## 5. Frontend

- [x] 5.1 Add the "Monthly update" card with the baseline index, preview, "Keep", save and turn off to the Assets page; verify with tests for admin, other user, off, failed update, and saving only after the preview.
- [x] 5.2 Mark pinned stocks and stocks being removed in the list, and add the pin control to the detail page; verify with tests.
- [x] 5.3 Disable stocks in "Recommend assets" while a target is set; verify with tests for setting the target and turning it off without a reload.
- [x] 5.4 Add universe updates to the Runs page with filter and detail page; verify with tests for order, filter, total, failed and unknown update.
- [x] 5.5 Label trades and runs as "Universe removal" on the portfolio page; verify with a test.

## 6. Overall checks

- [x] 6.1 Run `ruff check`, `mypy`, all backend tests, the frontend type check and all frontend tests; verify that nothing new fails.
- [x] 6.2 On a scratch database with the real index lists, preview and save a target, start the job, and check the card, a portfolio's sale, a moved watchlist stock and the Runs page in the browser, also at 390 px width; remove the database and containers afterwards.
