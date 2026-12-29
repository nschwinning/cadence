# Proposal

## Why

Universe stocks are added by hand, mostly from the S&P 500, and never checked again. Three are not in it
(AES, ASML, CASH), and the sectors have drifted from the index: too much technology, too few industrials
and consumer stocks.
Portfolios should choose from a universe that stays balanced by itself.

## What Changes

- **The baseline index is the S&P 500.** The Assets page shows it to every user. It cannot be changed yet.
- An admin sets a **target number of stocks** (55 to 400) on the Assets page. Until then nothing is updated,
  so the deployment alone sells nothing.
- **A preview** shows what the update would add, remove and move before the target is saved.
- **Once a month**, on the first trading day, the application compares the universe with the baseline
  index, by fixed rules and without AI:
  - Stocks that are not in the index are removed.
  - Watchlist stocks that are in the index move to the universe and leave the watchlist.
  - Each sector gets its share of the index, but at least 5 stocks. Gaps are filled at once with the
    sector's largest companies.
  - Sectors with too many stocks are trimmed slowly, by at most 5% of the target per month.
- **Pinned stocks** are never removed. An admin can pin any stock, such as ASML. Stocks added by hand while
  a target is set are pinned automatically.
- **Portfolios sell a removed stock right away**, as they do for the watchlist, with the same Pushover
  messages.
- **Bots keep trading their stocks**, even when one leaves the universe. New bots can no longer choose it.
- Updates appear on the **Runs page** with their own filter and detail page.
- While a target is set, AI recommendations for universe stocks are disabled, and AI portfolios no longer
  add newly discovered stocks to the universe. Both would work against the update. Crypto stays possible.

Crypto is never changed. Not part of this change: a sector limit inside portfolios, and an "Update now"
button. Other indexes come later, together with several universes from which a user selects one per
portfolio.

## Capabilities

### New Capabilities

- `universe-updates`: the baseline index, the target, the preview, the monthly update, the sales it causes and its record.

### Modified Capabilities

- `assets`: pinning, and deleting a stock that bots refer to.
- `asset-recommendations`: no stock runs for the universe while a target is set.
- `ai-paper-trading`: no new stocks from AI discovery while a target is set.
- `rules-based-portfolios`: portfolios with the watchlist option also accept young universe stocks, so a
  stock is not sold just because it moved.
- `strategy-bots`: bots do not depend on the universe after they were created.
- `watchlist-updates`: the weekly update does not add stocks of the index.
- `app-shell`: the Assets page, the Runs page, the asset detail page and the label of the sales.

## Impact

- **API**: `GET /api/v1/universe/update`, `GET /api/v1/universe/update/preview` (admin),
  `PUT /api/v1/universe/target` (admin), `GET /api/v1/universe/updates` and `/{id}`,
  `POST /api/v1/universe/update-due` (cron token), `PUT /api/v1/assets/{id}/pin` (admin).
- **Backend**: a new `universe` package; the sale and deletion of removed stocks is shared with the
  watchlist.
- **Database**: one migration with the table `universe_updates`, a pin column on `assets`, and looser
  references from bots to assets.
- **Cron**: a new job, hourly from 10:15 to 15:15 New York on weekdays.
- **External sources**: the S&P 500 list on Wikipedia and the holdings file of the SPY fund, both free and
  without a key. No new dependency and no AI cost.
- **Frontend**: Assets, asset detail, Runs and portfolio detail pages.
