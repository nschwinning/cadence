# Tasks

## 1. Backend

- [x] 1.1 Add the list of updates (newest first, `limit`, `offset`, total) and the single update to the
  watchlist service and router, marking interrupted updates as failed first. Verify: API tests for order,
  paging and total, one update with its reasons, 404 for an unknown id, an interrupted update shown as
  failed, and reading as a `viewer`.
- [x] 1.2 Reject a watchlist run with 409 while a target is set. Verify: API tests that no run is created
  with a target, that a universe run is still queued, and that a watchlist run works after turning the
  target off.

## 2. Runs page

- [x] 2.1 Add the API functions, hooks and types for the list and the single update. Verify: the typecheck
  passes and the tests of 2.2 and 2.3 use them.
- [x] 2.2 List the updates in the Runs view with the "Watchlist" filter. Verify: tests for the order with
  mixed runs, the total, each filter's requests, the row's values, and the error state when one list fails.
- [x] 2.3 Add the detail page at `/runs/watchlist/:id`. Verify: tests for added and removed stocks with
  reasons, no change, a failed update, a running one, and an unknown id.

## 3. Watchlist page

- [x] 3.1 Shorten the last update in the "Weekly update" tile and link to its detail page. Verify: tests
  for the numbers, no change, the error of a failed update, and the link.
- [x] 3.2 Disable "Discover emerging companies" while a target is set, with the reason, show the backend's
  message when a run is refused, and adapt the text of the empty watchlist. Verify: tests with and without
  a target, after saving and after turning it off, and for a run in progress.
- [x] 3.3 Put both tiles in one row on wide screens. Verify: browser check in 4.2 at desktop and phone
  width.

## 4. Documentation and integration checks

- [x] 4.1 Update the part of `README.md` about the weekly watchlist update. Verify: the text matches the
  spec.
- [x] 4.2 In a local stack with stub data, run an update and check in the browser: both tiles at desktop
  and phone width, the disabled discovery before and after turning the target off, the Runs page with
  every filter, and the detail page. Verify: all behave as specified; the containers and data created for
  this are removed.
- [x] 4.3 Run backend `ruff`, `mypy` and `pytest`, and frontend tests and
  `npx tsc -p tsconfig.app.json --noEmit`. Verify: all pass.
