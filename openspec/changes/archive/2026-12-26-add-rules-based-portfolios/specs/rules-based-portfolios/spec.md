# Spec Delta

## Purpose

Let users create paper portfolios that are managed by the fixed portfolio rules instead of AI: a ranking
decides what to trade, with or without technical indicators, stocks only, rebalanced on a schedule, with the same order handling, protection and reporting as AI portfolios.

## ADDED Requirements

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
least 5,000 USD) and optionally the rule version (with indicators, the default, or without), a benchmark, a stop-loss, churn control and a savings plan. The
request SHALL be refused with 422 when it contains AI options. Only Alpaca keys SHALL be required.
The first purchases SHALL follow at the next scheduled rebalance.

#### Scenario: No AI key

- **WHEN** a user with Alpaca keys but no AI provider key builds a rules-based portfolio
- **THEN** the system SHALL accept the request

#### Scenario: Version not given

- **WHEN** a client asks for a rules-based portfolio without naming a rule version
- **THEN** the system SHALL build one with indicators

#### Scenario: AI option given

- **WHEN** a client asks for a rules-based portfolio with an AI model or a signal
- **THEN** the system SHALL answer 422 and create nothing

#### Scenario: Capital too small

- **WHEN** a client asks for a rules-based portfolio with 1,000 USD
- **THEN** the system SHALL answer 422 and name the minimum

### Requirement: Fixed choice of who manages a portfolio

Whether rules or AI manage a portfolio, and which rule version, SHALL be set when it is built and SHALL
NOT change afterwards.
Portfolios that existed before this choice SHALL stay managed by AI with unchanged behaviour.

#### Scenario: Existing portfolio

- **WHEN** the release with this choice is deployed
- **THEN** every existing portfolio SHALL still be managed by AI on its own model and cadence

#### Scenario: Build queued before the release

- **WHEN** a build request stored before the release is processed after it
- **THEN** it SHALL produce an AI portfolio

### Requirement: Monthly rules-based rebalance

A rebalance of a rules-based portfolio SHALL apply the portfolio's rule version (the main variant of the
portfolio rules, or the variant without indicators) to the owner's eligible universe stocks and the current holdings, and SHALL trade toward the resulting
weights. It SHALL run at the first scheduled rebalance of each month, and at the first one after the
build. It SHALL NOT call an AI and SHALL NOT add assets to the universe.

#### Scenario: First trading day of a month

- **WHEN** the scheduled rebalance runs on the first trading day of March
- **THEN** the portfolio SHALL be decided on closes up to the last trading day of February and rebalanced

#### Scenario: No stock passes

- **WHEN** a new portfolio with indicators is rebalanced and no stock passes both indicator checks
- **THEN** the run SHALL succeed without an order and the portfolio SHALL stay in cash until the next month

#### Scenario: Without indicators

- **WHEN** a new portfolio without indicators is rebalanced and its best-ranked stock is in a downtrend
- **THEN** that stock SHALL be bought, because only the ranking decides

#### Scenario: Later in the month

- **WHEN** the scheduled rebalance runs again on the next trading day
- **THEN** the portfolio SHALL be skipped as not yet due

#### Scenario: Weekend crypto rebalance

- **WHEN** the crypto-only rebalance runs
- **THEN** rules-based portfolios SHALL be skipped

### Requirement: Prices for the live rules

The live ranking and indicators SHALL use freshly loaded, split-adjusted daily closes from the same source and feed
as the default portfolio backtest, up to the last completed trading day. If prices cannot be loaded
or fewer than 80% of the eligible stocks can be ranked, the rebalance SHALL fail without placing an
order and SHALL be tried again at the next scheduled rebalance.

#### Scenario: Stock split during the year

- **WHEN** a stock split 4-for-1 three months ago and its price otherwise did not move
- **THEN** its score SHALL be 0 and its averages SHALL show no jump

#### Scenario: Price source unavailable

- **WHEN** the prices cannot be loaded on the first trading day of a month
- **THEN** no order SHALL be placed, the run SHALL state the reason, and the portfolio SHALL be due again on the next trading day

### Requirement: Stopped stocks are not bought back

A stock sold by the stop-loss of a rules-based portfolio SHALL NOT be bought again by the rules until
its waiting period has ended. The next best-ranked stock that may be bought SHALL take its place.

#### Scenario: Stopped stock still ranks high

- **WHEN** a stock was stopped 3 days ago, is still waiting and ranks 2nd at the monthly rebalance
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
