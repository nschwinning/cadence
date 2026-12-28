# Spec Delta

## ADDED Requirements

### Requirement: Portfolio backtest start form

The Backtests page SHALL let the user choose between a bot backtest and a portfolio backtest before
starting one. The portfolio form SHALL offer the period, capital, costs and price feed with their
default values and SHALL describe the rules and the four fixed variants. The run list SHALL show each run's type.

#### Scenario: Start with defaults

- **WHEN** a user chooses the portfolio backtest and submits without changes
- **THEN** the UI SHALL start the run and show it in the list as a portfolio backtest

#### Scenario: Rejected run

- **WHEN** the system rejects the run
- **THEN** the form SHALL show the reason and keep the entries

### Requirement: Portfolio backtest result page

The page of a portfolio backtest SHALL show progress while it runs. After success it SHALL show the
decision checks, the effect of the indicators, a table with the figures of the variants and
comparisons, the returns per calendar year, a chart of their values over time, the limits of the results and the report download.

#### Scenario: Checks at a glance

- **WHEN** a user opens a succeeded portfolio backtest
- **THEN** each decision check SHALL be shown as passed or not passed in words, with its figures

#### Scenario: Failed run

- **WHEN** a user opens a failed portfolio backtest
- **THEN** the page SHALL show the reason and no result
