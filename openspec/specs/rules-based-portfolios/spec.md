# rules-based-portfolios Specification

## Purpose

Let users create paper portfolios that are managed by the fixed portfolio rules instead of AI: a ranking
decides what to trade, with or without technical indicators, stocks only, rebalanced on a schedule, with the same order handling, protection and reporting as AI portfolios.

## Requirements

### Requirement: Rules-based portfolios switch

The system SHALL offer building rules-based portfolios only while the `RULES_PORTFOLIOS_ENABLED`
setting is on and the deployment trades paper money. The setting SHALL be off by default. While they are
not offered, the build endpoint SHALL answer 404. Existing rules-based portfolios SHALL stay managed.

#### Scenario: Off by default

- **WHEN** `RULES_PORTFOLIOS_ENABLED` is not set and a user asks for a rules-based portfolio
- **THEN** the system SHALL answer 404 and create nothing

#### Scenario: Live money

- **WHEN** `RULES_PORTFOLIOS_ENABLED` is `true` in a deployment that trades live money
- **THEN** the system SHALL answer 404 and create nothing

#### Scenario: Switched off later

- **WHEN** the setting is turned off while a rules-based portfolio is active
- **THEN** it SHALL still be valued and rebalanced, and the user SHALL be able to close it

### Requirement: Building a rules-based portfolio

While rules-based portfolios are offered, a user SHALL be able to build one by giving the capital (at
least 5,000 USD) and optionally the rule version (with indicators, the default, or without), the
rebalance schedule (daily, weekly or monthly, the default), a benchmark, a stop-loss, churn control and
a savings plan. Churn control SHALL be on by default with a minimum holding period of 0 days. The
request SHALL be refused with 422 when it contains AI options. Only Alpaca keys SHALL be required.
The first purchases SHALL follow at the next scheduled rebalance, whatever the schedule.

#### Scenario: No AI key

- **WHEN** a user with Alpaca keys but no AI provider key builds a rules-based portfolio
- **THEN** the system SHALL accept the request

#### Scenario: Version not given

- **WHEN** a client asks for a rules-based portfolio without naming a rule version
- **THEN** the system SHALL build one with indicators

#### Scenario: Schedule given

- **WHEN** a client asks for a rules-based portfolio with weekly rebalancing
- **THEN** the system SHALL build one that is rebalanced weekly and SHALL report this schedule with the portfolio

#### Scenario: Schedule not given

- **WHEN** a client asks for a rules-based portfolio without naming a schedule
- **THEN** the system SHALL build one that is rebalanced monthly

#### Scenario: Unknown schedule

- **WHEN** a client asks for a rules-based portfolio with an hourly schedule
- **THEN** the system SHALL answer 422 and create nothing

#### Scenario: AI option given

- **WHEN** a client asks for a rules-based portfolio with an AI model or a signal
- **THEN** the system SHALL answer 422 and create nothing

#### Scenario: Capital too small

- **WHEN** a client asks for a rules-based portfolio with 1,000 USD
- **THEN** the system SHALL answer 422 and name the minimum

### Requirement: Fixed choice of who manages a portfolio

Whether rules or AI manage a portfolio, which rule version, and the schedule of a rules-based portfolio
SHALL be set when it is built and SHALL NOT change afterwards.
Portfolios that existed before this choice SHALL stay managed by AI with unchanged behaviour.
Rules-based portfolios that existed before the choice of a schedule SHALL stay monthly and keep their
churn settings.

#### Scenario: Existing portfolio

- **WHEN** the release with this choice is deployed
- **THEN** every existing portfolio SHALL still be managed by AI on its own model and cadence

#### Scenario: Build queued before the release

- **WHEN** a build request stored before the release is processed after it
- **THEN** it SHALL produce an AI portfolio

#### Scenario: Existing rules-based portfolio

- **WHEN** the release with the choice of a schedule is deployed
- **THEN** every existing rules-based portfolio SHALL still be rebalanced monthly with its own holding period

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

### Requirement: Prices for the live rules

The live ranking and indicators SHALL use freshly loaded, split-adjusted daily closes from the same source and feed
as the default portfolio backtest, up to the last completed trading day. If prices cannot be loaded
or fewer than 80% of the eligible universe stocks can be ranked, the rebalance SHALL fail without placing an
order and SHALL be tried again at the next scheduled rebalance, whatever the schedule. Watchlist stocks
SHALL NOT count in this share.

#### Scenario: Stock split during the year

- **WHEN** a stock split 4-for-1 three months ago and its price otherwise did not move
- **THEN** its score SHALL be 0 and its averages SHALL show no jump

#### Scenario: Price source unavailable

- **WHEN** the prices of a weekly or monthly portfolio cannot be loaded on the day it is due
- **THEN** no order SHALL be placed, the run SHALL state the reason, and the portfolio SHALL be due again on the next trading day

#### Scenario: Watchlist stocks too young to rank

- **WHEN** every universe stock can be ranked and no watchlist stock of the portfolio has enough closes
- **THEN** the rebalance SHALL succeed with the universe stocks

#### Scenario: Universe prices missing

- **WHEN** fewer than 80% of the eligible universe stocks can be ranked but all watchlist stocks can
- **THEN** the rebalance SHALL fail without placing an order

### Requirement: Stopped stocks are not bought back

A stock sold by the stop-loss of a rules-based portfolio SHALL NOT be bought again by the rules until
its waiting period has ended. The next best-ranked stock that may be bought SHALL take its place.

#### Scenario: Stopped stock still ranks high

- **WHEN** a stock was stopped 3 days ago, is still waiting and ranks 2nd at a scheduled rebalance
- **THEN** it SHALL NOT be bought and the next best-ranked stock that the rule version lets the portfolio buy SHALL be bought instead

### Requirement: Shared portfolio features

Rules-based portfolios SHALL have the same order handling, order reconciliation, churn control,
stop-loss, savings plan, capital increase, value history, benchmark comparison, notifications,
closing and archiving as AI portfolios.

#### Scenario: Daily value

- **WHEN** the daily value snapshot runs
- **THEN** it SHALL record a value for every active rules-based portfolio

#### Scenario: Closing

- **WHEN** a user closes a rules-based portfolio while the market is open
- **THEN** its positions SHALL be sold and the portfolio SHALL end like an AI portfolio

### Requirement: Recorded decisions

Each rebalance of a rules-based portfolio SHALL store the ranking with scores and indicator
values, the day of the last close used, the target weights and the reason for each stock bought, kept or sold. It SHALL record no AI
model and no AI cost.

#### Scenario: Looking up a sale

- **WHEN** a user opens the run in which a stock was sold
- **THEN** the run SHALL state the condition that failed with its values, the stock's rank and the rank limit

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
