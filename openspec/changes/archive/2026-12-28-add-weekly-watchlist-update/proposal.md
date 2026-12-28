# Proposal

## Why

The watchlist only changes when an admin starts "Discover", and nothing ever leaves it. It should stay
current by itself, at a size the admin chooses.

## What Changes

- An admin sets a **target size in % of the number of universe assets** on the Watchlist page. Until a
  target is set, there is no automatic update, so the deployment alone sells nothing.
- **Once a week**, on the first trading day, the application updates the watchlist:
  - It checks price, daily turnover and tradability of every watchlist stock again and removes the ones
    that fail.
  - Above the target, it removes the stocks the AI rates weakest. Below the target, it adds new ones.
  - At the target, it replaces a stock only when the AI finds a better one, at most 20% of the target per
    week. A week can therefore end without a change.
  - A removed stock is not suggested again for 90 days.
- **Portfolios sell a removed stock right away**: every active AI or rules-based portfolio that holds it
  sells all of it, whatever its rebalance schedule, holding period or churn control say. The stock is
  deleted once no portfolio holds it.
- **Pushover**: one notification when the watchlist changed, and one per portfolio that had to sell.
- The Watchlist page shows the target, the current size and the last update with reasons.

Not part of this change: moving stocks from the watchlist to the universe, an "Update now" button, sales
after a manual deletion, and any automatic change of the universe.

## Capabilities

### New Capabilities

- `watchlist-updates`: the target size, the weekly update, the sales it causes and the notifications.

### Modified Capabilities

- `app-shell`: the weekly update on the Watchlist page and the label of the sales on the portfolio page.

## Impact

- **API**: `GET /api/v1/watchlist/update`, `PUT /api/v1/watchlist/target` (admin),
  `POST /api/v1/watchlist/update-due` (cron token). Assets report whether they are being removed.
- **Backend**: a new `watchlist` package, a review call in the recommender agent, a sell step shared with
  the stop-loss, and the candidate lists of both rebalance flows.
- **Database**: one migration with the table `watchlist_updates` and one column on `assets`.
- **Cron**: a new job, hourly from 10:30 to 15:30 New York on weekdays.
- **Cost**: one AI run with web search per week on the platform keys.
- **Frontend**: the Watchlist page and the portfolio detail page.
- **Order**: builds on `add-watchlist-to-rules-portfolios`, which is applied first.
