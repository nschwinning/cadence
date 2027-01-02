## MODIFIED Requirements

### Requirement: Universe of a portfolio backtest

A user SHALL be able to choose the universe of a portfolio backtest; without a choice it SHALL be the
S&P 500. The run SHALL store and report it. Runs from before this change SHALL report the S&P 500. An index
fund that followed the universe's index during the whole selectable period SHALL be used in every comparison,
check and chart: SPY for the S&P 500, MDY for the S&P MidCap 400 and IJR for the S&P SmallCap 600.

#### Scenario: MidCap run

- **WHEN** a user starts a portfolio backtest with the S&P MidCap 400 universe
- **THEN** the run SHALL use only stocks of that universe and SHALL report it in the list and the detail view

#### Scenario: Comparison of a MidCap run

- **WHEN** a run on the S&P MidCap 400 universe finishes
- **THEN** its result SHALL compare the variants with MDY and with holding the same stocks, and SHALL name both

#### Scenario: Older run

- **WHEN** a user opens a portfolio backtest that ran before there were several universes
- **THEN** it SHALL report the S&P 500 universe

#### Scenario: Comparison of a SmallCap run

- **WHEN** a run on the S&P SmallCap 600 universe finishes
- **THEN** its result SHALL compare the variants with IJR and with holding the same stocks, and SHALL name both
