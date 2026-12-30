## ADDED Requirements

### Requirement: Update after the S&P 500 universe changed

With a target set, a successful update of the S&P 500 universe that finishes after the start of the last
successful watchlist update SHALL make one more full watchlist update due, also in a week that already had
one. An update of the S&P MidCap 400 universe and a failed universe update SHALL NOT do so.

#### Scenario: Stocks moved to the S&P 500 universe

- **WHEN** the watchlist was updated on Monday and the S&P 500 universe is updated on Tuesday, taking 5
  stocks from the watchlist
- **THEN** the next job run with an open market SHALL update the watchlist to its target size, and later
  runs in that week SHALL NOT update it again

#### Scenario: Both updates are due on the same day

- **WHEN** the S&P 500 universe is updated first and the watchlist after it
- **THEN** no second watchlist update SHALL run in that week

#### Scenario: Extra update fails

- **WHEN** the watchlist update after a universe update fails
- **THEN** it SHALL be tried again on the next trading day

#### Scenario: Other universe or failed universe update

- **WHEN** the S&P MidCap 400 universe is updated, or the update of the S&P 500 universe fails, in a week
  in which the watchlist was already updated
- **THEN** no further watchlist update SHALL run in that week

## MODIFIED Requirements

### Requirement: Target size of the watchlist

An administrator SHALL be able to set the target size of the watchlist as a whole percentage from 1 to 50
of the number of assets in the S&P 500 universe, crypto included, and to turn it off. The target number of
stocks SHALL be that percentage of the current S&P 500 universe, rounded to the nearest whole number and
at least 1. While no target is set, the system SHALL NOT update the watchlist by itself. Every signed-in
user SHALL be able to read the target.

#### Scenario: Target follows the universe

- **WHEN** the target is 10% and the S&P 500 universe has 135 assets
- **THEN** the target size SHALL be 14 stocks

#### Scenario: No target

- **WHEN** no target was ever set and the scheduled job runs
- **THEN** the watchlist SHALL stay unchanged and no AI call SHALL be made

#### Scenario: Outside the range

- **WHEN** an administrator submits 0 or 60
- **THEN** the system SHALL answer 422 and keep the previous target

#### Scenario: Not an administrator

- **WHEN** a user without the admin role submits a target
- **THEN** the system SHALL answer 403 and keep the previous target

#### Scenario: Second universe

- **WHEN** the target is 10%, the S&P 500 universe has 135 assets and the S&P MidCap 400 universe has 130 stocks
- **THEN** the target size SHALL be 14 stocks

### Requirement: Weekly schedule

With a target set, the system SHALL update the watchlist once per calendar week (Monday to Sunday, New
York time), and once more after an update of the S&P 500 universe, at the first scheduled job run while
the US stock market is open. A failed update SHALL be tried again on the next trading day, at most once
per day, until one succeeds. The job endpoint SHALL require the cron token.

#### Scenario: Monday is a holiday

- **WHEN** the market is closed on Monday and open on Tuesday
- **THEN** the update SHALL run on Tuesday

#### Scenario: Already updated

- **WHEN** the job runs again after a successful update in the same week and the S&P 500
  universe was not updated since
- **THEN** no second update SHALL run

#### Scenario: Failed update

- **WHEN** the update fails on Monday
- **THEN** it SHALL NOT be repeated on Monday and SHALL be tried again on Tuesday

#### Scenario: Target set in the middle of a week

- **WHEN** an administrator sets the first target on a Wednesday before a job run with an open market
- **THEN** the first update SHALL run on that Wednesday

#### Scenario: Missing or wrong token

- **WHEN** the job endpoint is called without the valid cron token
- **THEN** the system SHALL refuse the call and change nothing

### Requirement: New stocks of an update

An update SHALL add only stocks that the brokerage trades, that pass the price and the daily turnover
criterion, that are neither in the S&P 500 universe nor on the watchlist, and that no watchlist update
removed in the last 90 days. A stock of the S&P MidCap 400 universe MAY be added and SHALL then be in both
lists. A stock added this way SHALL be a normal watchlist stock with its evaluation and fundamentals. The
90 days SHALL NOT apply to a recommendation run started by a user.

#### Scenario: Removed three weeks ago

- **WHEN** the AI proposes a stock that an update removed three weeks ago
- **THEN** the update SHALL NOT add it

#### Scenario: Too little turnover

- **WHEN** a proposed stock fails the daily turnover criterion
- **THEN** the update SHALL NOT keep it

#### Scenario: Stock of the MidCap universe

- **WHEN** the AI proposes a stock that is in the S&P MidCap 400 universe and passes both criteria
- **THEN** the update SHALL add it to the watchlist and it SHALL stay in the universe

#### Scenario: Stored stock fails a criterion

- **WHEN** the AI proposes a stock of the S&P MidCap 400 universe that fails the daily turnover criterion
- **THEN** it SHALL NOT join the watchlist and SHALL stay in the universe

### Requirement: Stocks being removed are not bought

From the moment an update removes a stock, no portfolio SHALL buy it unless the portfolio's universe keeps
it. A rebalance that runs while a portfolio still has to sell such a stock SHALL give it a target weight
of zero, whatever the AI answered.

#### Scenario: Rebalance before the sale

- **WHEN** a portfolio holds a stock being removed and its AI rebalance runs before the stock was sold
- **THEN** the rebalance SHALL NOT buy more of it

#### Scenario: Another portfolio

- **WHEN** a portfolio that includes the watchlist is rebalanced while a stock that is not in its universe
  is being removed
- **THEN** the stock SHALL NOT be among its candidates

### Requirement: Selling removed stocks

Directly after an update removed stocks, every active AI or rules-based portfolio that holds one that none
of its own lists keeps SHALL sell all of it, on its owner's account, whatever its schedule, holding period
or churn control say. Sales SHALL happen only while the market is open. When a portfolio cannot sell,
because of a running rebalance, an unfinished order for the stock or missing Alpaca keys, the job SHALL
try again at each later run. One portfolio's failure SHALL NOT stop the others.

#### Scenario: Monthly portfolio

- **WHEN** a stock held by a monthly portfolio is removed in the middle of the month
- **THEN** the portfolio SHALL sell it in the same job run

#### Scenario: Rebalance in progress

- **WHEN** a portfolio holding the stock is being rebalanced
- **THEN** it SHALL be skipped and SHALL sell the stock at a later job run

#### Scenario: Order not filled yet

- **WHEN** the sell order was sent and is not filled yet
- **THEN** no second sell order SHALL be sent for the same shares

#### Scenario: Recorded sale

- **WHEN** a portfolio sold a removed stock
- **THEN** the trade and the run SHALL name the watchlist removal as their cause and SHALL NOT refer to an AI run

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off while stocks are still being removed
- **THEN** those stocks SHALL still be sold and deleted

#### Scenario: Universe keeps the stock

- **WHEN** a stock is removed from the watchlist and an S&P MidCap 400 portfolio holds it while that universe contains it
- **THEN** the portfolio SHALL keep it

### Requirement: Deleting removed stocks

A removed stock SHALL leave the watchlist once no active portfolio still has to sell it, no such portfolio
has an unfinished order for it and no rebalance is running that could still buy it. It SHALL then be
deleted unless a universe contains it. Until then it SHALL stay visible and be marked as being removed.
Past trades of the stock SHALL stay unchanged.

#### Scenario: Nobody holds it

- **WHEN** an update removes a stock no portfolio holds
- **THEN** it SHALL be deleted in the same job run

#### Scenario: Still held

- **WHEN** one portfolio could not sell the stock yet
- **THEN** the stock SHALL stay on the watchlist, marked as being removed

#### Scenario: In the MidCap universe

- **WHEN** an update removes a watchlist stock that is also in the S&P MidCap 400 universe
- **THEN** it SHALL leave the watchlist and SHALL NOT be deleted

### Requirement: Index stocks do not join the watchlist

While the S&P 500 universe has a target, a watchlist update SHALL NOT add a stock that was in the S&P 500
at the last successful update of that universe. It SHALL also not add a stock that an update of the S&P
500 universe removed in the last 90 days. Members of the S&P MidCap 400 SHALL be allowed.

#### Scenario: Stock of the index

- **WHEN** the AI proposes a stock for the watchlist that is in the S&P 500
- **THEN** the watchlist update SHALL NOT add it

#### Scenario: Recently removed from the universe

- **WHEN** the AI proposes a stock that is outside the S&P 500 and was removed from the S&P 500 universe
  last month
- **THEN** the watchlist update SHALL NOT add it

#### Scenario: Member of the MidCap index

- **WHEN** the AI proposes an eligible stock that is in the S&P MidCap 400 and not in the S&P 500
- **THEN** the watchlist update SHALL be able to add it
