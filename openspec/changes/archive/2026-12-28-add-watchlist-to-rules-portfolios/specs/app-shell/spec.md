# Spec Delta

## MODIFIED Requirements

### Requirement: Rules-based portfolio form

The form for a rules-based portfolio SHALL let the user choose between the rules with indicators
(preselected) and without, and SHALL explain the difference and state that it cannot be changed later.
It SHALL let the user choose daily, weekly or monthly (preselected) rebalancing, SHALL say when each
schedule trades, and SHALL state that the schedule cannot be changed later.
Besides this it SHALL offer only the capital, the benchmark, the stop-loss,
churn control, the savings plan and including watchlist assets (off), with the same defaults as the AI build form, except that the minimum
holding period SHALL be 0 days. It SHALL state that
the portfolio holds stocks only. It SHALL say that the stop-loss was not part of
the backtest.

#### Scenario: Reading the rules

- **WHEN** a user opens the form
- **THEN** it SHALL state in plain words when the chosen rule version buys, keeps and sells a stock and when money stays in cash

#### Scenario: Choosing the rules without indicators

- **WHEN** a user chooses the rules without indicators and submits the form
- **THEN** the UI SHALL request a portfolio with that rule version

#### Scenario: Choosing a schedule

- **WHEN** a user chooses daily rebalancing and submits the form
- **THEN** the UI SHALL request a rules-based portfolio with daily rebalancing, and its detail view SHALL show "Daily" as the rebalance cadence

#### Scenario: Build with defaults

- **WHEN** a user submits the form without changes
- **THEN** the UI SHALL request a rules-based portfolio with indicators, monthly rebalancing, 10,000 USD, the S&P 500 benchmark, no stop-loss, no watchlist assets, and churn control on with a minimum holding period of 0 days

#### Scenario: Capital below the minimum

- **WHEN** a user enters less than 5,000 USD
- **THEN** the form SHALL name the minimum and SHALL NOT submit

#### Scenario: Including watchlist assets

- **WHEN** a user enables "Include watchlist assets" and submits the form
- **THEN** the UI SHALL request a portfolio that includes them, and the form SHALL have said which watchlist stocks count and that the choice cannot be changed later

### Requirement: Rules-based portfolios in lists and details

Portfolio lists and the detail view SHALL state whether AI, rules with indicators or rules without
indicators manage a portfolio. For
a rules-based portfolio the detail view SHALL hide everything that only concerns AI: signals, risk
profile, learning feedback and prompt version. It SHALL show whether the portfolio includes watchlist assets. Its run page SHALL show the ranking and the reason for each
decision in place of the AI's reasoning.

#### Scenario: Telling portfolios apart

- **WHEN** a user has one portfolio of each rule version and one AI portfolio and opens the list
- **THEN** each SHALL be labelled with what manages it

#### Scenario: Reading a run

- **WHEN** a user opens a completed rebalance of a rules-based portfolio
- **THEN** each stock bought, kept or sold SHALL be shown with its rank, its indicators and the reason

#### Scenario: Watchlist option on the detail view

- **WHEN** a user opens a rules-based portfolio that includes watchlist assets
- **THEN** the detail view SHALL show the option as on
