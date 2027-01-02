# universe-updates Specification

## Purpose
Keep the stocks of each stock universe aligned with its index and balanced across the sectors of that index,
at a size an administrator chooses, so that portfolios always select from a current and balanced set.

## Requirements

### Requirement: Target number of universe stocks

An administrator SHALL be able to set a target number of stocks for each stock universe and to turn it off: a
whole number from 55 to 400 for the S&P 500 and from 55 to 300 for the S&P MidCap 400. While a universe
has no target, the system SHALL NOT update it by itself. Every signed-in user SHALL be able to read the
targets. The Crypto universe SHALL have no target and SHALL never be changed by an update.

#### Scenario: No target

- **WHEN** no target was ever set and the scheduled job runs
- **THEN** the universe SHALL stay unchanged and no index list SHALL be loaded

#### Scenario: Outside the range

- **WHEN** an administrator submits 50 or 500 for the S&P 500, or 350 for the S&P MidCap 400
- **THEN** the system SHALL answer 422 and keep the previous target

#### Scenario: Not an administrator

- **WHEN** a user without the admin role submits a target
- **THEN** the system SHALL answer 403 and keep the previous target

#### Scenario: Crypto

- **WHEN** the S&P 500 universe has 131 stocks, the Crypto universe has 4 assets and the target is 130
- **THEN** the update SHALL count 131 and SHALL leave the Crypto universe alone

#### Scenario: Only one universe has a target

- **WHEN** the S&P 500 has the target 130 and the S&P MidCap 400 has none
- **THEN** only the S&P 500 universe SHALL be updated

### Requirement: Baseline index

Each stock universe SHALL have one baseline index: the S&P 500 or the S&P MidCap 400. The Crypto universe
SHALL have none. Every signed-in user SHALL
be able to read which index a universe uses. The system SHALL NOT offer a way to change it. In this
specification, "the universe" is the universe being updated and "the index" is its baseline index.

#### Scenario: Read the index

- **WHEN** a signed-in user reads the state of the monthly update of the S&P 500 universe, with or without a
  target
- **THEN** the answer SHALL name the S&P 500 as the baseline index

#### Scenario: Second universe

- **WHEN** a signed-in user reads the state of the monthly update of the S&P MidCap 400 universe
- **THEN** the answer SHALL name the S&P MidCap 400 as the baseline index

### Requirement: Preview of an update

An administrator SHALL be able to see, for one universe and any allowed target, which stocks an update
would add, remove and move now, with a reason each, the current and planned number of stocks per sector,
and how many active portfolios would have to sell each stock to remove or to move. The preview SHALL
change nothing. It SHALL say that a stock to add can be replaced by the next largest one if it turns out
not to be eligible.

#### Scenario: Before the first update

- **WHEN** an administrator asks for a preview with the target 130
- **THEN** the answer SHALL list the planned changes and the universe SHALL stay unchanged

#### Scenario: Lists not available

- **WHEN** the index lists cannot be loaded
- **THEN** the system SHALL answer with an error that says so

#### Scenario: Not an administrator

- **WHEN** a user without the admin role asks for a preview
- **THEN** the system SHALL answer 403

#### Scenario: Move that leads to a sale

- **WHEN** a watchlist stock would move to the S&P 500 universe and one S&P MidCap 400 portfolio with the watchlist holds it
- **THEN** the preview SHALL say that one portfolio would sell it

### Requirement: Monthly schedule

The system SHALL update each universe with a target once per calendar month (New York time), at the first
scheduled job run of the month while the US stock market is open. A failed update SHALL be tried again on
the next trading day, at most once per day, until one succeeds in that month. The job endpoint SHALL
require the cron token.

#### Scenario: Month starts on a weekend

- **WHEN** the first day of the month is a Saturday and the market is open on Monday
- **THEN** the update SHALL run on Monday

#### Scenario: Already updated

- **WHEN** the job runs again after a successful update of every universe with a target in the same month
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

Each update SHALL load the current members of the index from two independent sources. It SHALL fail
without a change when one cannot be loaded, contains an unexpected number of stocks (S&P 500: fewer than
480 or more than 520, S&P MidCap 400: fewer than 380 or more than 420), is older than 14 days by its own
date, or differs from the other in more than 10 stocks. A stock SHALL count as outside the index only when
both lists lack it, and SHALL be added only when both contain it.

#### Scenario: One list is incomplete

- **WHEN** one source returns only 300 stocks
- **THEN** the update SHALL fail and no stock SHALL be added, removed or moved

#### Scenario: One list is a few days behind

- **WHEN** a universe stock is missing in one list and still in the other
- **THEN** the stock SHALL stay in the universe

#### Scenario: Different spelling of a symbol

- **WHEN** one list says `BRK.B` and the universe has `BRK-B`
- **THEN** both SHALL be treated as the same stock

#### Scenario: List of the wrong index

- **WHEN** a source for the S&P MidCap 400 returns 503 stocks
- **THEN** the update SHALL fail and change nothing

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
index, with at least 5 stocks per sector and never more than the sector has companies in the index, so
that the shares add up to the target. The sector SHALL be the one the index uses. Pinned stocks outside
the index SHALL NOT count towards a share and SHALL come on top of the target.

#### Scenario: Target 130

- **WHEN** the S&P 500 has 83 industrial, 77 financial, 76 technology, 60 health care, 48 consumer discretionary, 33 consumer staples, 30 utility, 29 real estate, 23 materials, 22 communication and 22 energy stocks
- **THEN** the shares SHALL be 21, 20, 20, 15, 12, 9, 8, 7, 6, 6 and 6

#### Scenario: Smallest target

- **WHEN** the target is 55
- **THEN** every sector SHALL get 5 stocks

#### Scenario: Pinned stock outside the index

- **WHEN** the target is 130 and only ASML is pinned and outside the index
- **THEN** the balanced universe SHALL have 131 stocks

#### Scenario: Small sector of the S&P MidCap 400

- **WHEN** the index has 5 communication stocks and the target is 130
- **THEN** the share of that sector SHALL be 5

#### Scenario: Not enough eligible companies

- **WHEN** a sector has a share of 5 and only 4 of its companies are eligible
- **THEN** the sector SHALL stay at 4 stocks and no other sector SHALL get more than its share

### Requirement: Watchlist stocks that join the index

Each update of the S&P 500 universe SHALL move every watchlist stock that is in the S&P 500 to that
universe, even when its sector is full, and the stock SHALL thereby leave the watchlist. It SHALL count
towards its sector and SHALL NOT be removed by the same update. A stock that is already being removed from
the watchlist SHALL NOT move. No S&P 500 portfolio SHALL sell a stock because it moved.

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
the next largest. A stock that is already stored because of another list SHALL be added like any other. It
SHALL add at most one share class per company. A larger company outside the universe SHALL NOT replace a
stock that is still in the index.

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

#### Scenario: Candidate is on the watchlist

- **WHEN** the next stock to add to the S&P MidCap 400 universe is on the watchlist and eligible
- **THEN** it SHALL be in both lists

#### Scenario: Stored candidate is not eligible

- **WHEN** a candidate that is on the watchlist fails the history criterion
- **THEN** it SHALL NOT join the universe and SHALL stay on the watchlist

### Requirement: Trimming a sector

When sectors have more stocks than their share, an update SHALL remove stocks from them, never below the
share and at most 5% of the target (rounded up) in total. Stocks no active portfolio would have to sell
SHALL go first, then those with the smallest index weight. Pinned stocks SHALL NOT be removed. Until later
updates finish the trimming, the universe MAY be larger than its target.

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

From the moment an update removes a stock, no portfolio SHALL buy it because of this universe, and it
SHALL NOT be offered as a stock of this universe for new bots or backtests. A rebalance that runs while a
portfolio still has to sell it SHALL give it a target weight of zero.

#### Scenario: Rebalance before the sale

- **WHEN** a rules-based or AI portfolio is rebalanced while it holds a stock being removed that none of its
  lists keeps
- **THEN** the rebalance SHALL NOT buy more of it

#### Scenario: New bot

- **WHEN** a user creates a bot for the whole universe while a stock is being removed
- **THEN** the bot SHALL NOT include it

### Requirement: Selling and deleting removed universe stocks

Every active AI or rules-based portfolio that holds a removed stock and has it in none of its own lists
any more SHALL sell all of it, under the same rules as for a stock removed from the watchlist. The trade
and the run SHALL name the universe removal as their cause. The stock SHALL be marked as being removed
from the universe until the removal ends, and SHALL be deleted when no other list has it.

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
the universe and these stocks to the administrator who last set its target. When a portfolio sells removed
stocks, its owner SHALL get one notification with the portfolio, the stocks and the realized result, or
that a sale is not filled yet. Without Pushover keys, nothing SHALL be sent and the work SHALL continue.

#### Scenario: Stocks changed

- **WHEN** an update adds 2 stocks, removes 1 and moves 1
- **THEN** one notification SHALL name all four

#### Scenario: No change

- **WHEN** an update ends without a change
- **THEN** no notification SHALL be sent

### Requirement: Record of universe updates

The system SHALL store every update with its universe, time, status, target, the added, removed and moved
stocks with a reason each, and the error of a failed one. Every signed-in user SHALL be able to read the
target, the current number of stocks and the last update of each universe, the list of all updates, newest
first, and each single update.

#### Scenario: Reasons are readable

- **WHEN** a user reads an update that removed a stock
- **THEN** the answer SHALL contain the stock and why it was removed

#### Scenario: Unknown update

- **WHEN** a user reads an update that does not exist
- **THEN** the system SHALL answer 404

#### Scenario: Older updates

- **WHEN** a user reads an update that was carried out before there were several universes
- **THEN** it SHALL name the S&P 500 universe

### Requirement: One update per job run

One job run SHALL carry out at most one universe update. When both universes are due, the S&P 500 SHALL be
first and the other SHALL follow at the next job run. A failed update of one universe SHALL NOT keep the
other from being updated on the same day.

#### Scenario: Both universes are due

- **WHEN** both universes have a target and the first job run of the month starts
- **THEN** it SHALL update the S&P 500 universe, and the next job run SHALL update the S&P MidCap 400 universe

#### Scenario: One universe fails

- **WHEN** the update of the S&P 500 universe failed today
- **THEN** the next job run of the same day SHALL update the S&P MidCap 400 universe

### Requirement: Moved stocks in portfolios of another universe

A portfolio with another universe than the S&P 500 that includes the watchlist SHALL sell a watchlist
stock that moved to the S&P 500 universe, under the same rules as for a stock removed from the watchlist.
Until it is sold, the watchlist SHALL show the stock as being removed. An update of the S&P MidCap 400
universe SHALL NOT move watchlist stocks.

#### Scenario: S&P 500 portfolio holds the stock

- **WHEN** a watchlist stock moves to the S&P 500 universe and an S&P 500 portfolio with the watchlist holds it
- **THEN** the portfolio SHALL keep it

#### Scenario: MidCap portfolio holds the stock

- **WHEN** a watchlist stock moves to the S&P 500 universe and an S&P MidCap 400 portfolio with the watchlist holds it
- **THEN** that portfolio SHALL sell it and SHALL name the watchlist removal as the cause

#### Scenario: MidCap update

- **WHEN** the S&P MidCap 400 universe is updated and a member of its index is on the watchlist
- **THEN** the stock SHALL stay on the watchlist
