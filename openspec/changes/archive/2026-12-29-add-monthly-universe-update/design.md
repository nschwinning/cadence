# Design

## Context

- The watchlist update already has the parts this change needs: mark a stock (`assets.removal_requested_at`),
  sell it in every portfolio, delete it, and show the update on the Runs page. `watchlist/removal.py` only
  looks at watchlist stocks, and its cause and texts say "watchlist".
- `bot_symbols` and `bot_positions` refer to `assets.id` with `RESTRICT`, also for stopped bots. Both store
  the ticker and the Alpaca symbol, and the engine uses only those to trade.
- Criteria are evaluated when an asset is added and not again for universe stocks.
- Checked on 2026-12-28: Wikipedia has 503 stocks and the SPY file 504. The only difference is a line in
  the SPY file that is not a stock.

## Goals / Non-Goals

**Goals:**

- The plan is a pure function of the lists, the assets, the pins and the holdings, so the preview and the
  update cannot differ in their rules.
- No stock is removed because of missing or wrong external data.

**Non-Goals:**

- Following index changes on the day they happen.
- A choice of indexes, or several universes.

## Decisions

### One baseline index for now

The S&P 500 is a constant in the code. The API returns its name, so the page does not repeat it. A choice
of indexes was considered. It fits better with several universes, where each has its own index and a user
selects the universe for a portfolio: with a single universe, changing the index would make every portfolio
sell. No setting or column is prepared for that now.

### Two free lists that check each other

Wikipedia supplies symbol, sector and company number (CIK); the SPY file supplies symbol, weight and its
own date. Both are needed anyway: Wikipedia has no weights and the SPY file no sectors. The weight gives
the order by size without a request per company. Both are read with the standard library (`HTMLParser`,
`zipfile` and `ElementTree`), behind an `IndexSource` protocol with a fake for tests. Symbols are compared
through `symbol_key`. The iShares file was considered, but its address returned a web page, not a file.

### Calculation of the shares

Each sector gets `target × sector stocks / index stocks`. A sector below 5 gets 5, and the rest is split
again among the others. Fractions are resolved by largest remainder, ties by sector name. With at most 400
stocks, no share exceeds the number of companies in a sector. The split uses the number of companies and
not their weight, because by weight technology would take over a third of the universe.

The donut charts keep the sectors from Yahoo. They differ from the index for 4 of the 128 stocks checked,
so the charts can be off by a stock or two.

### Order of an update

1. Load and check both lists, then calculate the plan.
2. Add the missing stocks through `add_asset`. A stock that is not eligible is deleted again and the next
   largest is tried. If its data is unavailable, its place stays open.
3. Evaluate the stocks to move again, and universe stocks that fail a criterion, so that a young stock
   becomes eligible once it is old enough.
4. In one transaction: move, mark the removals, and store the result.
5. Send the notification, then sell and delete.

A failure before step 4 removes and moves nothing. The update can be repeated safely, because stocks
already added fill their gap.

### Fill at once, trim slowly

Adding stocks sells nothing, so gaps are closed at once. Trimming causes sales and is limited to 5% of the
target. With the universe of 2026-11-10, no pins and the target 130, the first update removes 3 stocks that are not
in the index, moves 3, adds 17 and trims 7. The universe has 141 stocks afterwards, 134 after the second
and 130 after the third update.

### Shared removal

The selling and deleting code moves to a shared module and takes the membership and the cause. Each job
handles only its own stocks, so the two jobs cannot sell the same stock twice. The new cause is
`universe_removal`. The universe job runs at `15 10-15 * * 1-5` and the watchlist job at minute 30, so on a
day when both are due, stocks usually move before the watchlist is brought to its size.

### Bots refer to tickers

`asset_id` in both bot tables becomes nullable with `SET NULL`, and uniqueness changes from the asset to
the ticker. Keeping a stock while a bot uses it was considered, but one bot on the whole universe would
then block every removal. Stopping entries for removed stocks was rejected too, because the user chose the
bot's stocks on purpose.

### Young stocks after a move

RDDT has less than 5 years of prices. As a universe stock it would become ineligible, and a rules-based
portfolio with the watchlist option would sell it at its next rebalance, just because it joined the index.
These portfolios therefore accept universe stocks that fail only the history criterion. Portfolios without
the option do not change.

### No way back and forth between the lists

A stock that is trimmed from the universe could return through the watchlist and move again the next month.
Each successful update therefore stores the symbols of the index, and the watchlist update skips them. The
90-day block also covers removals from the universe.

### Interface

The card "Monthly update" on the Assets page works like the weekly one, with the baseline index at the top
and the preview before saving. The target is a key in `app_settings` and stores who set it.
`universe_updates` is its own table, because it has moved stocks and the index symbols. The Runs page gets
a third source next to portfolios and the watchlist.

## Risks / Trade-offs

- [The first update can sell several positions] → The preview names the stocks and how many portfolios hold
  them, and "Keep" pins one.
- [A source changes its format or address] → The checks fail, nothing changes, and the update is shown as
  failed. It is tried again every trading day, so the error stays visible.
- [A company changes its symbol] → The old symbol looks like a stock outside the index: portfolios sell
  it, and the new one comes back when its sector has a gap. This is rare and visible in the update.
- [Yahoo limits requests during the first update with about 17 new stocks] → Open places are filled a month
  later. If no candidate can be loaded, the update fails and is repeated the next trading day.
- [AI portfolios can no longer bring in new stocks] → Only while a target is set. Emerging companies still
  come in through the watchlist.
- [A moved stock can be trimmed later] → A small company in a full sector, such as RDDT, can leave after a
  few months. Pinning prevents it.

## Migration Plan

One migration adds the table and the pin column (default: not pinned) and changes the two bot references.
The job does nothing until a target is set. To stop, turn the target off; open sales still finish. A
downgrade fails while a bot refers to a deleted asset, because the old reference cannot be restored; the
migration checks this first and says so.
