# Design

## Context

- `assets.membership` holds exactly one of `universe` and `watchlist`. The pin and the removal mark are
  columns next to it. Eight modules query them, and `None` as a filter means "both lists".
- `ai_portfolio/stock_removal.py` sells a marked stock in **all** active portfolios, then deletes it.
- The two index sources are built for one index. The MidCap page on Wikipedia has the same table, but
  without the company number (CIK). The fund file of MDY has the same format as the one of SPY.
- Checked on 2026-12-29: 400 MidCap companies, 401 lines in the MDY file, all 400 matched, none of them in
  the S&P 500. The smallest is worth about $1.0 billion, which is our minimum.
- The universe job may run for 30 minutes, the same limit as the watchlist job.

## Goals / Non-Goals

**Goals:**

- Existing portfolios, bots and the S&P 500 universe behave as before after the migration.
- One rule decides for every portfolio which stocks it may buy and which it must sell.

**Non-Goals:**

- A general system for any number of indexes. A third one still needs a code change and a check of its sources.
- Moving stocks between the two universes when a company changes its index.

## Decisions

### One table for the lists of a stock

`asset_lists (asset_id, list, is_pinned, removal_requested_at)`, unique per asset and list, replaces the
three columns of `assets`. `list` is `sp500`, `sp_midcap_400` or `watchlist`. A stock then has one row in
`assets`, so prices, criteria and fundamentals exist once. Two alternatives were rejected: one asset row
per universe would load every price twice and break the unique ticker, and one column per universe would
repeat the pin and the mark each time.

Crypto has no row. Every query for the assets of a universe adds it in one shared function, so no caller
has to remember it.

### The universes are constants

Each universe is an entry in the code: key, name, index, addresses of its two sources, limits, benchmark
and comparison fund. A table was considered, but nobody can edit universes, and every entry needs sources
that were checked by hand.

| | S&P 500 | S&P MidCap 400 |
|---|---|---|
| Target | 55–400 | 55–300 |
| Accepted size of the lists | 480–520 | 380–420 |
| Second list, comparison fund | SPY | MDY |
| Benchmark | `^GSPC` | `^MID` |

The limits for the age of the fund file and for the difference between the lists stay the same for both.

### The lists of a portfolio

A session gets a `universe` column, frozen like `include_watchlist`. One function returns its lists: the
universe, plus the watchlist if included. Build, rebalance, the preview, the removal and the backtest use
it. `None` as "every list" disappears from the rebalance, because it would now offer MidCap stocks to an
S&P 500 portfolio. Reads that must work for every stock held (prices, stop-loss, closing, sector names)
look at all assets, whatever their list.

### Selling and the end of a removal

A portfolio must sell a stock with a mark when it holds it and none of its own lists has the stock without
a mark. The list row is deleted when no active portfolio must sell the stock any more, and the asset is
deleted when no row is left. The existing conditions on open orders and running rebalances stay.

The rule looks at the lists of the portfolio, not at the list the stock was removed from. A portfolio that
holds a stock from none of its lists therefore sells it too, and no asset is deleted while an active
portfolio holds it.

### A watchlist stock joins the S&P 500

The stock gets its S&P 500 row. If a MidCap portfolio with the watchlist holds it, the watchlist row is
marked for removal and the watchlist job sells it there. Otherwise the row is deleted at once. Keeping it
in MidCap portfolios was considered, but they could then hold a stock that is in none of their lists, and
no later rule would ever sell it. The forms say this before the user chooses the option.

### Sectors and share classes of the MidCap 400

A sector's share is never larger than its number of companies in the index. This matters for
Communication Services, which has 5 companies: exactly the minimum per sector. If one is not eligible, the
sector stays one short, and the update shows that. Where the CIK is missing, two share classes count as
one company when their names are equal without a trailing "(Class A)" or similar.

### One update per job run

The job runs hourly from 10:15 to 15:15 New York time. It carries out the first due update, S&P 500 first,
so both together never exceed the 30 minutes of one run. A second cron entry was rejected, because two
updates at the same time could add the same stock and would compete for the Yahoo limit. "One attempt per
day" counts per universe, so a failure of one does not hold up the other. Selling after an update runs for
all universes in every run, as today.

### A candidate that is already stored

The update adds a list row to a stored stock instead of a new asset. If the stock is not eligible, only
the new row is dropped, never the asset. Index stocks that are on the watchlist move to the S&P 500 and
join the MidCap 400 in addition.

### API

`GET /universes` returns both universes. The existing `/universe/...` endpoints and the asset list, add,
evaluation and recommendation endpoints take a `universe` parameter with the default `sp500`. The path for
the cron job stays, so the cron container needs no change. Assets report `lists` instead of `membership`,
`is_pinned` and `removal_requested_at`.

Deleting an asset takes an optional `list`. With it, only this membership ends; the asset is deleted if it
was the last one. The delete button on the Assets page always sends it.

### Backtests, bots and orchestrators

A portfolio backtest stores its universe in its settings. A MidCap run uses MDY with its own series name
`mdy`, so that stored results never say "SPY" for something else. Bot backtests keep SPY, because they can
mix stocks of both universes. For bots, `whole_universe` becomes the key of a universe or nothing.
Orchestrators stay on the S&P 500: their catalog and limits were set with large, liquid stocks in mind.

### Benchmark

The form suggests the benchmark of the chosen universe until the user picks another one. The API default
stays the S&P 500, so existing clients and portfolios do not change.

## Risks / Trade-offs

- [A query is missed and mixes the universes] → The three columns are removed, so the type check finds
  every use. A test with stocks in both universes covers each caller.
- [More daily work on the Raspberry Pi] → Prices, indicators and the price model run for all stocks. With
  130 and 100 stocks that is about 1.7 times today's work. Start with a small target and check the job
  times in QA. The target can be lowered at any time.
- [A long first update] → It adds up to the whole target, for example 100 stocks. If the time runs out,
  the update counts as failed after an hour and is repeated the next trading day; stocks already added
  fill their gap, so it gets further each time.
- [MidCap stocks trade less and move more] → The liquidity and size criteria stay unchanged. The smallest
  companies of the index can fail them, and the next one is taken.
- [A company moves from the MidCap 400 to the S&P 500] → It leaves one universe and joins the other at
  their next updates. MidCap portfolios sell it, S&P 500 portfolios can buy it.
- [Names without CIK hide a second share class] → At worst two classes of one company are in the universe.

## Migration Plan

One migration on top of `c6e8a0b2d4f7`: create `asset_lists` and fill it from the three columns (universe →
S&P 500, watchlist → watchlist, no row for crypto), then drop the columns. Universe updates, the
evaluation, recommendation runs and sessions get a universe column with the value `sp500`. The setting for
the target is renamed to one key per universe. Stored settings of backtests are not rewritten: a missing
universe means S&P 500.

The MidCap universe is empty until an administrator saves a target. To stop using it, turn the target off;
its stocks stay. A downgrade is refused while the MidCap universe has a stock or a portfolio, and the
migration says so. Verify both directions on a scratch database.
