# Spec Delta

## ADDED Requirements

### Requirement: Schedule comparison on the portfolio backtest page

The page of a succeeded portfolio backtest SHALL show the schedule comparison as a table with one row
per version and schedule, together with its note. The other tables and the chart SHALL keep showing
the monthly variants and comparisons only.

#### Scenario: Comparing schedules

- **WHEN** a user opens a succeeded portfolio backtest
- **THEN** monthly, weekly and daily SHALL be listed below each other for the version with indicators
  and for the one without

#### Scenario: Older run

- **WHEN** a user opens a run without weekly and daily simulations
- **THEN** the page SHALL show no schedule comparison and SHALL otherwise be unchanged

### Requirement: Schedules in the portfolio backtest form

The portfolio start form SHALL say that the rules are tested monthly and that weekly and daily
rebalancing are simulated for comparison. It SHALL NOT offer a schedule to choose.

#### Scenario: Reading the form

- **WHEN** a user opens the portfolio backtest form
- **THEN** it SHALL name all three schedules and SHALL contain no field for them
