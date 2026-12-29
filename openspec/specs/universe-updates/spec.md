# universe-updates Specification

## Purpose
Keep the stocks of the universe aligned with the S&P 500 and balanced across its sectors, at a size an
administrator chooses, so that portfolios always select from a current and balanced set.

## Requirements

### Requirement: Target number of universe stocks

An administrator SHALL be able to set the target number of universe stocks, a whole number from 55 to 400,
and to turn it off. While no target is set, the system SHALL NOT update the universe by itself. Every
signed-in user SHALL be able to read the target. Crypto SHALL NOT count and SHALL never be changed by an
update.

#### Scenario: No target

- **WHEN** no target was ever set and the scheduled job runs
- **THEN** the universe SHALL stay unchanged and no index list SHALL be loaded

#### Scenario: Outside the range

- **WHEN** an administrator submits 50 or 500
- **THEN** the system SHALL answer 422 and keep the previous target

#### Scenario: Not an administrator

- **WHEN** a user without the admin role submits a target
- **THEN** the system SHALL answer 403 and keep the previous target

#### Scenario: Crypto

- **WHEN** the universe has 131 stocks and 4 crypto assets and the target is 130
- **THEN** the update SHALL count 131 and SHALL leave the crypto assets alone

### Requirement: Baseline index

The baseline index of the universe SHALL be the S&P 500. Every signed-in user SHALL be able to read which
index is used. The system SHALL NOT offer a way to change it. In this specification, "the index" is the
baseline index.

#### Scenario: Read the index

- **WHEN** a signed-in user reads the state of the monthly update, with or without a target
- **THEN** the answer SHALL name the S&P 500 as the baseline index

### Requirement: Preview of an update

An administrator SHALL be able to see, for any allowed target, which stocks an update would add, remove and
move now, with a reason each, the current and planned number of stocks per sector, and how many active
portfolios hold each stock to remove. The preview SHALL change nothing. It SHALL say that a stock to add
can be replaced by the next largest one if it turns out not to be eligible.

#### Scenario: Before the first update

- **WHEN** an administrator asks for a preview with the target 130
- **THEN** the answer SHALL list the planned changes and the universe SHALL stay unchanged

#### Scenario: Lists not available

- **WHEN** the index lists cannot be loaded
- **THEN** the system SHALL answer with an error that says so

#### Scenario: Not an administrator

- **WHEN** a user without the admin role asks for a preview
- **THEN** the system SHALL answer 403

### Requirement: Monthly schedule

With a target set, the system SHALL update the universe once per calendar month (New York time), at the
first scheduled job run of the month while the US stock market is open. A failed update SHALL be tried
again on the next trading day, at most once per day, until one succeeds in that month. The job endpoint
SHALL require the cron token.

#### Scenario: Month starts on a weekend

- **WHEN** the first day of the month is a Saturday and the market is open on Monday
- **THEN** the update SHALL run on Monday

#### Scenario: Already updated

- **WHEN** the job runs again after a successful update in the same month
- **THEN** no second update SHALL run

#### Scenario: Failed update

- **WHEN** the update fails on the first trading day
- **THEN** it SHALL NOT be repeated that day and SHALL be tried again on the next trading day

#### Scenario: Target set in the middle of a month

- **WHEN** an administrator sets the first target on a trading day before a job run
- **THEN** the first update SHALL run at that job run

#### Scenario: Missing or wrong token

- **WHEN** the job endpoint is called without the valid cron token
- **THEN** the system SHALL refuse the call and change nothing

### Requirement: Checked index lists

Each update SHALL load the current members of the index from two independent sources. It SHALL fail without
a change when one cannot be loaded, contains fewer than 480 or more than 520 stocks, is older than 14 days
by its own date, or differs from the other in more than 10 stocks. A stock SHALL count as outside the index
only when both lists lack it, and SHALL be added only when both contain it.

#### Scenario: One list is incomplete

- **WHEN** one source returns only 300 stocks
- **THEN** the update SHALL fail and no stock SHALL be added, removed or moved

#### Scenario: One list is a few days behind

- **WHEN** a universe stock is missing in one list and still in the other
- **THEN** the stock SHALL stay in the universe

#### Scenario: Different spelling of a symbol

- **WHEN** one list says `BRK.B` and the universe has `BRK-B`
- **THEN** both SHALL be treated as the same stock

### Requirement: Stocks outside the index

Each update SHALL remove every universe stock that is not in the index, unless it is pinned. The
number of these removals SHALL NOT be limited.

#### Scenario: Left the index

- **WHEN** a universe stock that is not pinned is in neither list
- **THEN** the update SHALL remove it and name this as the reason

#### Scenario: Pinned stock

- **WHEN** a pinned stock such as ASML is not in the index
- **THEN** it SHALL stay in the universe

### Requirement: Sector shares

The target SHALL be split among the 11 sectors of the index in proportion to their number of stocks in the
index, with at least 5 stocks per sector, so that the shares add up to the target. The sector SHALL be the
one the index uses. Pinned stocks outside the index SHALL NOT count towards a share and SHALL come on top
of the target.

#### Scenario: Target 130

- **WHEN** the S&P 500 has 83 industrial, 77 financial, 76 technology, 60 health care, 48 consumer discretionary, 33 consumer staples, 30 utility, 29 real estate, 23 materials, 22 communication and 22 energy stocks
- **THEN** the shares SHALL be 21, 20, 20, 15, 12, 9, 8, 7, 6, 6 and 6

#### Scenario: Smallest target

- **WHEN** the target is 55
- **THEN** every sector SHALL get 5 stocks

#### Scenario: Pinned stock outside the index

- **WHEN** the target is 130 and only ASML is pinned and outside the index
- **THEN** the balanced universe SHALL have 131 stocks

### Requirement: Watchlist stocks that join the index

Each update SHALL move every watchlist stock that is in the index to the universe, even when its sector is
full, and the stock SHALL thereby leave the watchlist. It SHALL count towards its sector and SHALL NOT be
removed by the same update. A stock that is already being removed from the watchlist SHALL NOT move. No
portfolio SHALL sell a stock because it moved.

#### Scenario: Watchlist stock is in the index

- **WHEN** PLTR is on the watchlist and in the index
- **THEN** the update SHALL make it a universe stock and it SHALL no longer be on the watchlist

#### Scenario: Sector is full

- **WHEN** a watchlist stock in the index belongs to a sector that has more stocks than its share
- **THEN** it SHALL still move, and a later update MAY trim it like any other stock

#### Scenario: Already being removed

- **WHEN** the watchlist update already removed a stock that is in the index and a portfolio still holds it
- **THEN** the stock SHALL NOT move and SHALL be sold and deleted

### Requirement: Filling a sector

When a sector has fewer stocks than its share, an update SHALL add as many as are missing, largest index
weight first. It SHALL add only stocks that are eligible and that the brokerage trades, and otherwise take
the next largest. It SHALL add at most one share class per company. A larger company outside the universe
SHALL NOT replace a stock that is still in the index.

#### Scenario: Sector below its share

- **WHEN** the industrial sector has 12 stocks and a share of 21
- **THEN** the update SHALL add the 9 largest eligible industrial stocks that are not in the universe

#### Scenario: Company not eligible

- **WHEN** the largest missing company fails the history criterion
- **THEN** it SHALL NOT be added and the next largest SHALL take its place

#### Scenario: Second share class

- **WHEN** the universe has GOOG
- **THEN** the update SHALL NOT add GOOGL

#### Scenario: Data for a company not available

- **WHEN** the market data of one candidate cannot be loaded
- **THEN** its place SHALL stay open until the next update instead of going to a smaller company

### Requirement: Trimming a sector

When sectors have more stocks than their share, an update SHALL remove stocks from them, never below the
share and at most 5% of the target (rounded up) in total. Stocks no active portfolio holds SHALL go first,
then those with the smallest index weight. Pinned stocks SHALL NOT be removed. Until later updates finish
the trimming, the universe MAY be larger than its target.

#### Scenario: Limit per update

- **WHEN** the target is 130 and the sectors together have 18 stocks too many
- **THEN** the update SHALL remove 7 of them, and later updates the rest

#### Scenario: Order

- **WHEN** a sector has one stock too many and only its smallest stock is held by a portfolio
- **THEN** the update SHALL remove the smallest of the stocks no portfolio holds

### Requirement: Failed updates remove nothing

When the index lists fail their check, the brokerage cannot be reached, or the market data of every
candidate is unavailable, the update SHALL be recorded as failed with a readable reason. It SHALL NOT
remove or move any stock. Stocks already added by it SHALL stay and SHALL be part of the record.

#### Scenario: Market data not available

- **WHEN** stocks are missing and the market data provider answers for none of the candidates
- **THEN** the update SHALL fail, no stock SHALL be removed, and no portfolio SHALL sell

### Requirement: Universe stocks being removed are not bought

From the moment an update removes a stock, no portfolio SHALL buy it, and it SHALL NOT be offered for new
bots or backtests. A rebalance that runs while a portfolio still holds it SHALL give it a target weight of
zero.

#### Scenario: Rebalance before the sale

- **WHEN** a rules-based or AI portfolio is rebalanced while it holds a stock being removed
- **THEN** the rebalance SHALL NOT buy more of it

#### Scenario: New bot

- **WHEN** a user creates a bot for the whole universe while a stock is being removed
- **THEN** the bot SHALL NOT include it

### Requirement: Selling and deleting removed universe stocks

Every active AI or rules-based portfolio that holds a removed stock SHALL sell all of it, under the same
rules as for a stock removed from the watchlist. The trade and the run SHALL name the universe removal as
their cause. The stock SHALL be deleted once no active portfolio holds it, no portfolio order for it is
unfinished and no rebalance is running. Until then it SHALL be marked as being removed.

#### Scenario: Monthly portfolio

- **WHEN** a stock held by a monthly portfolio is removed in the middle of its month
- **THEN** the portfolio SHALL sell it in the same job run

#### Scenario: Cannot sell yet

- **WHEN** the portfolio is being rebalanced, has an unfinished order for the stock or its owner has no Alpaca keys
- **THEN** the job SHALL try again at each later run, without a second order for the same shares

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off while stocks are still being removed
- **THEN** those stocks SHALL still be sold and deleted

#### Scenario: Nobody holds it

- **WHEN** an update removes a stock no portfolio holds
- **THEN** it SHALL be deleted in the same job run

### Requirement: Notifications about universe updates

When an update added, removed or moved stocks, the system SHALL send one Pushover notification that names
them to the administrator who last set the target. When a portfolio sells removed stocks, its owner SHALL
get one notification with the portfolio, the stocks and the realized result, or that a sale is not filled
yet. Without Pushover keys, nothing SHALL be sent and the work SHALL continue.

#### Scenario: Stocks changed

- **WHEN** an update adds 2 stocks, removes 1 and moves 1
- **THEN** one notification SHALL name all four

#### Scenario: No change

- **WHEN** an update ends without a change
- **THEN** no notification SHALL be sent

### Requirement: Record of universe updates

The system SHALL store every update with its time, status, target, the added, removed and moved stocks
with a reason each, and the error of a failed one. Every signed-in user SHALL be able to read the target,
the current number of stocks, the last update, the list of all updates, newest first, and each single
update.

#### Scenario: Reasons are readable

- **WHEN** a user reads an update that removed a stock
- **THEN** the answer SHALL contain the stock and why it was removed

#### Scenario: Unknown update

- **WHEN** a user reads an update that does not exist
- **THEN** the system SHALL answer 404
