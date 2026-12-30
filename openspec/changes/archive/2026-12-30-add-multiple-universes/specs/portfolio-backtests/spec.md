## ADDED Requirements

### Requirement: Universe of a portfolio backtest

A user SHALL be able to choose the universe of a portfolio backtest; without a choice it SHALL be the
S&P 500. The run SHALL store and report it. Runs from before this change SHALL report the S&P 500. For a run
on the S&P MidCap 400 universe, the index fund MDY SHALL take the place of SPY in every comparison, check
and chart.

#### Scenario: MidCap run

- **WHEN** a user starts a portfolio backtest with the S&P MidCap 400 universe
- **THEN** the run SHALL use only stocks of that universe and SHALL report it in the list and the detail view

#### Scenario: Comparison of a MidCap run

- **WHEN** a run on the S&P MidCap 400 universe finishes
- **THEN** its result SHALL compare the variants with MDY and with holding the same stocks, and SHALL name both

#### Scenario: Older run

- **WHEN** a user opens a portfolio backtest that ran before there were several universes
- **THEN** it SHALL report the S&P 500 universe

## MODIFIED Requirements

### Requirement: Starting a portfolio backtest

A user SHALL be able to start a portfolio backtest by choosing a period, a starting capital, the fee and
slippage per side, and the price feed. By default the period SHALL run from the earliest allowed start to
the last completed trading day, with SIP prices, 10,000 USD, no fee and 3 bps slippage. The run SHALL use
all stocks of the chosen universe that are eligible when it is started and SHALL store them with its
settings.

#### Scenario: Run accepted

- **WHEN** a user starts a portfolio backtest with the default values
- **THEN** the system SHALL answer 202 with a queued run

#### Scenario: Missing Alpaca keys

- **WHEN** a user without Alpaca keys starts a portfolio backtest
- **THEN** the system SHALL refuse it, name the missing keys and create no run

### Requirement: Portfolio backtest validation

The system SHALL answer 422 with the reason, and create no run, when the period starts before 2017-02-01
with SIP or before 2021-08-02 with IEX, is shorter than 12 months or does not end before today, when the
capital is below 5,000 USD, or when fewer than 30 stocks of the chosen universe are eligible.

#### Scenario: Start without a year of history

- **WHEN** a user starts a portfolio backtest from 2016-06-01 with SIP
- **THEN** the system SHALL answer 422 and name 2017-02-01 as the earliest start

#### Scenario: Capital too small for the positions

- **WHEN** a user starts a portfolio backtest with 1,000 USD
- **THEN** the system SHALL answer 422 and name the minimum

#### Scenario: Universe too small

- **WHEN** a user starts a portfolio backtest on a universe with 12 eligible stocks
- **THEN** the system SHALL answer 422 and name the universe and the minimum of 30
