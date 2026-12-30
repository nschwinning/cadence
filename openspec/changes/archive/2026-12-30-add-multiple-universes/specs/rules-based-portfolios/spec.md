## ADDED Requirements

### Requirement: Universe of a rules-based portfolio

A user SHALL be able to choose the universe when building a rules-based portfolio; without a choice it
SHALL be the S&P 500. In this specification, "the universe" is the universe of the portfolio. The rules,
their ranking and their limits SHALL be the same for every universe.

#### Scenario: MidCap portfolio

- **WHEN** a rules-based portfolio with the S&P MidCap 400 universe and without the watchlist is rebalanced
- **THEN** only eligible stocks of that universe and the current holdings SHALL be ranked

#### Scenario: Universe not given

- **WHEN** a client asks for a rules-based portfolio without naming a universe
- **THEN** the system SHALL build one with the S&P 500 universe

## MODIFIED Requirements

### Requirement: Watchlist stocks in rules-based portfolios

A user SHALL be able to include watchlist stocks when building a rules-based portfolio. The option SHALL
be off by default and SHALL NOT change after the build. While it is on, the rules SHALL also rank the
watchlist stocks that pass the price, daily turnover and market cap criteria, whatever their history
criterion says. The same SHALL apply to universe stocks that fail only the history criterion. Portfolios
built before this option SHALL have it off.

#### Scenario: Option not given

- **WHEN** a client asks for a rules-based portfolio without naming the option
- **THEN** the portfolio SHALL be decided on eligible universe stocks only

#### Scenario: Young company

- **WHEN** a portfolio with the option is rebalanced and a watchlist stock with 2 years of prices fails only the history criterion
- **THEN** that stock SHALL be ranked and SHALL be bought if its rank and the rule version allow it

#### Scenario: Too small

- **WHEN** a watchlist stock failed the market cap criterion
- **THEN** it SHALL NOT be ranked or bought

#### Scenario: Universe stock without enough history

- **WHEN** a universe stock fails the history criterion
- **THEN** it SHALL be ranked in a portfolio with the option, and SHALL NOT be ranked in any other

#### Scenario: Young stock moves to the universe

- **WHEN** a portfolio with the option holds a watchlist stock with 3 years of prices and the stock moves to
  the universe of the portfolio
- **THEN** the next rebalance SHALL rank it as before and SHALL NOT sell it as no longer eligible

#### Scenario: Removed from the watchlist

- **WHEN** a portfolio with the option holds a watchlist stock that is no longer on the watchlist or in the
  portfolio's universe
- **THEN** the next rebalance SHALL sell it as no longer eligible

#### Scenario: Backtest

- **WHEN** a user starts a portfolio backtest
- **THEN** it SHALL use eligible stocks of the chosen universe only

### Requirement: Scheduled rules-based rebalance

A rebalance of a rules-based portfolio SHALL apply the portfolio's rule version (the main variant of the
portfolio rules, or the variant without indicators) to the eligible stocks of its universe, the watchlist
stocks if the portfolio includes them, and the current holdings, and SHALL trade toward the resulting
weights. It SHALL run at the first scheduled rebalance after the build. After that it SHALL run at every
scheduled rebalance of a trading day (daily), at the first one of each calendar week starting on Monday
(weekly), or at the first one of each calendar month (monthly). It SHALL NOT call an AI and SHALL NOT add
assets to the universe.

#### Scenario: First trading day of a month

- **WHEN** the scheduled rebalance runs on the first trading day of March for a monthly portfolio
- **THEN** the portfolio SHALL be decided on closes up to the last trading day of February and rebalanced

#### Scenario: No stock passes

- **WHEN** a new portfolio with indicators is rebalanced and no stock passes both indicator checks
- **THEN** the run SHALL succeed without an order and the portfolio SHALL stay in cash until its next due rebalance

#### Scenario: Without indicators

- **WHEN** a new portfolio without indicators is rebalanced and its best-ranked stock is in a downtrend
- **THEN** that stock SHALL be bought, because only the ranking decides

#### Scenario: Later in the month

- **WHEN** the scheduled rebalance of a monthly portfolio runs again on the next trading day of the same month
- **THEN** the portfolio SHALL be skipped as not yet due

#### Scenario: Weekly after a Monday holiday

- **WHEN** a weekly portfolio was last rebalanced on a Monday and the next Monday is a market holiday
- **THEN** it SHALL be skipped for the rest of the first week and rebalanced on the Tuesday after the holiday

#### Scenario: Daily

- **WHEN** a daily portfolio was rebalanced yesterday and the scheduled rebalance runs today
- **THEN** it SHALL be rebalanced on closes up to yesterday

#### Scenario: Trend lost the day after buying

- **WHEN** a daily portfolio with indicators and default churn settings bought a stock yesterday and that stock lost its long-term uptrend at yesterday's close
- **THEN** the stock SHALL be sold today

#### Scenario: Weekend crypto rebalance

- **WHEN** the crypto-only rebalance runs
- **THEN** rules-based portfolios SHALL be skipped, also those with a daily schedule
