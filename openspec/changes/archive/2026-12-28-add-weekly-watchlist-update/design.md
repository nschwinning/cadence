# Design

## Context

- `assets.service.add_asset` is the only place that evaluates criteria and checks tradability; nothing
  updates the results later. Portfolio positions refer to tickers, so deleting an asset does not break
  them, but it deletes the price history used to value them.
- Recommendation runs already search emerging companies on the platform keys, but only look for new names.
- `ai_portfolio/stop_loss.py` already sells single positions outside a rebalance, with the order journal,
  the reconciler and the case "sent, not filled yet".
- `OwnerJobs` gives a job each owner's broker and notifier. The import of existing keys puts Pushover keys
  only in the user's own set, so the platform set usually has none.

## Goals / Non-Goals

**Goals:**

- No stock is removed because of missing data or a failed AI call.
- No sale is sent twice and no removed stock is bought again.

**Non-Goals:**

- Judging universe assets.
- Selling at a better moment than "right away".

## Decisions

### One hourly job that is usually idle

`POST /watchlist/update-due` runs at `30 10-15 * * 1-5` New York, about an hour after the rebalances. It
ends at once when the market is closed. Otherwise it runs the update if one is due, sells what is still
open and deletes what is no longer held. The hourly repetition finishes sales that were blocked by a
rebalance or an unfilled order on the same day. A purely weekly schedule would miss holidays and leave
such sales open for a week.

An update is due when a target is set, no update succeeded since Monday, and none was tried today. A row
with status `running` blocks a second one; after an hour it counts as failed. The request runs
synchronously with a limit of 1800 seconds, so a failure shows up as a failed cron job.

### Mark first, sell, then delete

`assets.removal_requested_at` marks a stock. Deleting it at once would drop its prices while portfolios
still hold it. Marked stocks are left out of the AI candidates and of the watchlist stocks for the rules,
and the AI's target for a marked holding is dropped before the orders are planned.

### Order of an update

1. Evaluate all watchlist stocks again with the logic of `add_asset`, extracted into a shared function.
2. Work out the numbers: too many, missing, and the limit for replacements (20% of the target, rounded up).
3. One AI call gets the remaining stocks with name, sector, date added and market cap, the excluded
   tickers and these numbers. It returns the stocks to remove, weakest first, and new candidates, best
   first, each with a reason.
4. Validate and add candidates through `add_asset`. A candidate that fails price or turnover is deleted
   again. Every stock added beyond the missing ones allows one replacement.
5. Mark the removals, store the result and send the notification in that order.

Tickers in the answer that are not on the watchlist are ignored. Two separate calls (rate, then search)
would cost more and could not compare old and new stocks.

### Market cap and history never remove a stock

The watchlist exists for companies that do not meet these two yet. Price and turnover protect against
stocks that are hard to sell. If a stock's market cap falls below the limit, the stored result changes and
rules-based portfolios sell it at their next rebalance by their own rule.

### Shared sell step

The part of `_stop_out_position` that reconciles, checks for unfinished orders, sells and books moves into
a function used by both. The stop-loss keeps its quarantine and its message. A close through
`flows/close.py` is not used, because it ends the whole portfolio.

### Storage

`watchlist_updates` is its own table instead of more columns on `recommendation_run`: it has removals, a
target and one row per attempt. The 90-day block reads the removals from it. The target is a key in
`app_settings`, which also stores who set it and therefore who gets the notification.

### Interface

`GET /watchlist/update` returns the target, the current size and the last update. The card on the page
sits above "Discover emerging companies", which stays. Stocks added there beyond the target are trimmed by
the next update.

## Risks / Trade-offs

- [The first update after setting a small target can sell several positions] → The page shows the number of
  stocks and the consequence before saving.
- [The AI's rating is a judgement, not a measured signal] → The weekly limit, the 90-day block and the
  stored reasons keep changes small and traceable. Reductions to the target are not limited.
- [More trades for portfolios that include the watchlist] → A stock is only replaced when a better one is
  found. Portfolios without the watchlist are not affected.
- [Weekly rebalances run before the update] → Weekly portfolios can buy a new stock only a week later, or
  a month later for monthly ones.
- [An owner without Alpaca keys keeps the stock marked for a long time] → It stays valued and visible, and
  the job reports the skipped owner.

## Migration Plan

One migration adds the table and the nullable column. The job does nothing until a target is set. To stop,
turn the target off; open sales still finish. A downgrade drops both, and marked stocks become normal
watchlist stocks again.
