# watchlist-updates Specification

## Purpose

Keep the shared watchlist current at a size an administrator chooses, and make sure portfolios do not
keep stocks that were removed from it.

## Requirements

### Requirement: Target size of the watchlist

An administrator SHALL be able to set the target size of the watchlist as a whole percentage from 1 to 50
of the number of stocks in the S&P 500 universe, and to turn it off. The target number of
stocks SHALL be that percentage of the current S&P 500 universe, rounded to the nearest whole number and
at least 1. While no target is set, the system SHALL NOT update the watchlist by itself. Every signed-in
user SHALL be able to read the target.

#### Scenario: Target follows the universe

- **WHEN** the target is 10% and the S&P 500 universe has 135 stocks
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

- **WHEN** the target is 10%, the S&P 500 universe has 135 stocks and the S&P MidCap 400 universe has 130 stocks
- **THEN** the target size SHALL be 14 stocks

#### Scenario: Crypto does not count

- **WHEN** the target is 20%, the S&P 500 universe has 156 stocks and the Crypto universe has 4 assets
- **THEN** the target size SHALL be 31 stocks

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

### Requirement: Stocks that no longer qualify

Each update SHALL evaluate the criteria of every watchlist stock again on current data and store the
results. It SHALL remove a stock that the brokerage no longer trades or that fails the price or the daily
turnover criterion. Failing the market cap or the history criterion SHALL NOT remove a stock. When current
data for a stock is missing, the system SHALL keep the stock and its stored results.

#### Scenario: Turnover dropped

- **WHEN** a watchlist stock no longer reaches the minimum daily turnover
- **THEN** the update SHALL remove it and name the criterion as the reason

#### Scenario: Young company

- **WHEN** a watchlist stock fails only the history criterion
- **THEN** it SHALL NOT be removed for that reason

#### Scenario: Data not available

- **WHEN** the market data provider returns nothing for a stock
- **THEN** the stock SHALL NOT be removed for failing a criterion

### Requirement: Reaching the target size

After removing the stocks that no longer qualify, an update SHALL compare the rest with the target size.
Above it, the system SHALL remove as many stocks as there are too many, weakest first as rated by the AI;
stocks the AI did not rate SHALL stay until the next update. Below it, the system SHALL add up to as many
stocks as are missing. Stocks already being removed SHALL NOT count.

#### Scenario: Too many stocks

- **WHEN** 18 stocks qualify and the target size is 14
- **THEN** the update SHALL remove the 4 stocks the AI rated weakest

#### Scenario: Too few stocks

- **WHEN** 10 stocks qualify and the target size is 14
- **THEN** the update SHALL add up to 4 new stocks

#### Scenario: Not enough valid candidates

- **WHEN** 4 stocks are missing and only 2 candidates are valid
- **THEN** the update SHALL add 2 stocks and succeed

### Requirement: Replacing weaker stocks

When the watchlist is not above its target size, an update SHALL also replace existing stocks for which
the AI found a better new one, up to 20% of the target size (rounded up). A stock SHALL only be replaced
after its replacement was validated and added. When the AI finds nothing better, the watchlist SHALL stay
as it is.

#### Scenario: Better candidate

- **WHEN** the watchlist is at its target of 14 and the AI names 5 stocks to replace with 5 valid candidates
- **THEN** the update SHALL replace 3 stocks

#### Scenario: Candidate is not valid

- **WHEN** the AI names a stock to replace and no candidate passes the validation
- **THEN** the stock SHALL stay on the watchlist

#### Scenario: Nothing better

- **WHEN** the watchlist is at its target size and the AI names no stock to replace
- **THEN** the update SHALL succeed without a change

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

### Requirement: Failed updates change nothing further

When the AI call fails, the platform keys are missing or the brokerage cannot be reached, the update SHALL
be recorded as failed with a readable reason and SHALL NOT remove any stock.

#### Scenario: AI not available

- **WHEN** the AI call times out during an update
- **THEN** no stock SHALL be removed, no portfolio SHALL sell, and the update SHALL be shown as failed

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

### Requirement: Notifications about watchlist updates

When an update added or removed stocks, the system SHALL send one Pushover notification with the added and
the removed stocks to the administrator who last set the target. When a portfolio sells removed stocks, it
SHALL send one notification to the portfolio's owner with the portfolio, the stocks and the realized
result, or that a sale is not filled yet. Without Pushover keys, nothing SHALL be sent and the work SHALL
continue.

#### Scenario: Stocks changed

- **WHEN** an update adds 2 stocks and removes 1
- **THEN** one notification SHALL name all three

#### Scenario: No change

- **WHEN** an update ends without a change
- **THEN** no notification SHALL be sent

#### Scenario: Portfolio sells two stocks

- **WHEN** a portfolio sells two removed stocks in one job run
- **THEN** its owner SHALL get one notification that names both

### Requirement: Record of watchlist updates

The system SHALL store every update with its time, status, target size, the added and removed stocks with a
reason each, and the error of a failed one. Every signed-in user SHALL be able to read the target, the
current size, the last update, the list of all updates, newest first, and each single update.

#### Scenario: Reasons are readable

- **WHEN** a user reads the last update after it removed a stock
- **THEN** the answer SHALL contain the stock and why it was removed

#### Scenario: Older updates

- **WHEN** a user reads the list after three weekly updates
- **THEN** the answer SHALL contain all three, newest first, and their total number

#### Scenario: Unknown update

- **WHEN** a user reads an update that does not exist
- **THEN** the system SHALL answer 404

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
