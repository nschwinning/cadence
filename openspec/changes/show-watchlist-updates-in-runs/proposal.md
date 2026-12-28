# Proposal

## Why

Every weekly watchlist update is stored, but the app shows only the last one, and the Runs page does not
list any. On the Watchlist page the weekly update and "Discover emerging companies" take a full row each,
and a manual search stays possible although the weekly update fills the watchlist by itself.

## What Changes

- The **Runs** page lists the weekly watchlist updates together with builds, rebalances and closes, sorted
  by time, and gets the filter **"Watchlist"**. Updates that already ran are included.
- An update opens to a **detail page** with its time, status, duration, target size, the added and removed
  stocks with their reasons, and the error of a failed one.
- On the **Watchlist** page, "Weekly update" and "Discover emerging companies" sit **next to each other**
  on wide screens and below each other on narrow ones.
- To fit half the width, the "Weekly update" tile shows the last update in short (time, result, number of
  added and removed stocks) with a link to its detail page, instead of the full lists.
- While a target size is set, **"Discover emerging companies" is disabled** and says why. The backend
  refuses such a run as well.

Not part of this change: the sales a removal causes in portfolios (they stay on the portfolio's page),
discovery runs on the Runs page, and recommendations for the universe, which stay available.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `app-shell`: updates on the Runs page and their detail page, the layout of the Watchlist page, the short
  last update, the disabled discovery.
- `watchlist-updates`: all updates can be read, not only the last one.
- `asset-recommendations`: no watchlist run while a target size is set.

## Impact

- **API**: new `GET /api/v1/watchlist/updates` (paged) and `GET /api/v1/watchlist/updates/{id}`;
  `POST /api/v1/recommendations` answers 409 for a watchlist run while a target is set.
- **Backend**: the watchlist and recommendations services and routers.
- **Database**: no migration, the updates are already stored.
- **Frontend**: the Runs page, a new detail page and route, the Watchlist page and both tiles.
