# Spec Delta

## MODIFIED Requirements

### Requirement: Choosing who manages a new portfolio

While the deployment offers rules-based portfolios, the "New portfolio" control on the Portfolios page
SHALL open a dialog that first asks whether AI or technical rules manage the portfolio, with AI
preselected. It SHALL explain both in one or two sentences and SHALL state that the choice cannot be
changed later. It SHALL NOT mark technical rules as an experiment or show a warning about them.
Otherwise the dialog SHALL show the AI build form without a choice.

#### Scenario: Default choice

- **WHEN** a user opens the dialog
- **THEN** AI SHALL be selected and the existing AI build form SHALL be shown

#### Scenario: Choosing technical rules

- **WHEN** a user chooses technical rules
- **THEN** the form for a rules-based portfolio SHALL be shown without a warning

#### Scenario: Not offered

- **WHEN** the deployment does not offer rules-based portfolios and a user opens the dialog
- **THEN** the AI build form SHALL be shown and technical rules SHALL NOT be mentioned

### Requirement: Rules-based portfolio form

The form for a rules-based portfolio SHALL let the user choose between the rules with indicators
(preselected) and without, and SHALL explain the difference and state that it cannot be changed later.
It SHALL let the user choose daily, weekly or monthly (preselected) rebalancing, SHALL say when each
schedule trades, and SHALL state that the schedule cannot be changed later.
Besides this it SHALL offer only the capital, the benchmark, the stop-loss,
churn control and the savings plan, with the same defaults as the AI build form, except that the minimum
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
- **THEN** the UI SHALL request a rules-based portfolio with indicators, monthly rebalancing, 10,000 USD, the S&P 500 benchmark, no stop-loss, and churn control on with a minimum holding period of 0 days

#### Scenario: Capital below the minimum

- **WHEN** a user enters less than 5,000 USD
- **THEN** the form SHALL name the minimum and SHALL NOT submit
