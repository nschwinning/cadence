# Design

## Context

See proposal.md for the motivation. Three facts shape the approach:

- Portfolio runs are rows of `ai_portfolio_events`; each needs an owner and has a UUID. Watchlist updates
  are rows of `watchlist_updates` with an integer id and no owner.
- The Runs page loads the newest 50 runs and has no further pages; the heading shows the total.
- Both tiles of the Watchlist page can read the target from the same cached query (`useWatchlistState`).

## Goals / Non-Goals

**Goals:** updates in the run history without a migration and without a change to the portfolio run API.

**Non-Goals:** further pages in the Runs view, a common table for all kinds of runs, automatic refresh of
the Runs page.

## Decisions

**Updates keep their own table and endpoints.** `GET /watchlist/updates` (`limit` 1–100, default 50, and
`offset`; answers `items` and `total`) and `GET /watchlist/updates/{id}`. Storing updates as
`ai_portfolio_events` would need a migration, an invented owner, and exceptions wherever these rows are
read for learning, costs and portfolios. Both endpoints first mark interrupted updates as failed, as
`GET /watchlist/update` does today.

**The Runs page merges the two lists.** With "All" it loads the newest 50 of each, sorts them by time and
shows the first 50. These are always the correct newest 50, because each list delivers its own newest 50.
The total is the sum of both. A combined endpoint would only be needed for further pages. A filter loads
only the list it needs. If one of the needed lists fails, the page shows its error state, because a history
with silent gaps would be misleading.

**Rows are a discriminated union** of portfolio run and watchlist update, so each kind has its own row
rendering. For an update, "Actions" is the number of added plus removed stocks and "Searches", "Session"
and "Owner" show a dash.

**Own route `/runs/watchlist/:id`.** The detail page of portfolio runs reads trades, research and trends,
none of which an update has. The list of stocks with reasons moves from the "Weekly update" tile to the new
page.

**Discovery is blocked in both places.** The tile is disabled from the cached target, so saving a target
takes effect at once. The backend check covers a page opened before the target was set. It
comes before the check for a run in progress, because a watchlist request would otherwise be answered with a
running universe run, and raises its own error, which the router maps to 409. While the target is loading or could not be loaded, the tile stays usable and the backend decides.

**Layout.** One grid with two columns from Tailwind's `lg` width, one column below. Both tiles have the
same height.

## Risks / Trade-offs

- [More than 50 runs push older updates out of "All"] → the "Watchlist" filter shows the newest 50 updates,
  almost a year.
- [The reasons need one more click than today] → the tile links straight to the detail page.
