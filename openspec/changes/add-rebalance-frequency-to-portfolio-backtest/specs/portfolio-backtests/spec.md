# Spec Delta

## MODIFIED Requirements

### Requirement: Monthly trading at the next open

The four variants and the equal-weight comparison SHALL be decided after the last close before the
period starts and after the last close of each month. Every simulation SHALL trade at the open of the
trading day that follows a decision. Sales SHALL be made before purchases. An order for a stock
without a bar that day SHALL be skipped and recorded.

#### Scenario: Month end

- **WHEN** the last trading day of a month is Friday the 29th and the next trading day is Monday the 1st
- **THEN** the ranking SHALL use closes up to Friday and all orders SHALL fill at Monday's open

#### Scenario: Later prices change

- **WHEN** all bars after a decision day are replaced by other prices
- **THEN** every decision up to that day SHALL stay the same

## ADDED Requirements

### Requirement: Weekly and daily schedules

Every portfolio backtest SHALL also simulate the main variant and the variant without indicators with
weekly and with daily decisions: after the last close of each calendar week (Monday to Sunday) and
after every close. The first decision SHALL follow the last close before the period, as for the
monthly schedule. Rules, trading limits, capital and costs SHALL be the same for all schedules. The
user SHALL NOT be able to change the schedules.

#### Scenario: Week with a holiday

- **WHEN** the market is closed on a Friday
- **THEN** the weekly simulation SHALL decide after Thursday's close and trade at the next open

#### Scenario: Trend breaks within a month

- **WHEN** a held stock first fails the long-term trend check at the close of a Tuesday in mid-month
- **THEN** the daily simulation with indicators SHALL sell it at Wednesday's open
- **AND** the monthly one SHALL hold it at least until its next decision

#### Scenario: Nothing to change

- **WHEN** a daily decision keeps all stocks and every deviation is within the drift band
- **THEN** no order SHALL be placed that day

### Requirement: Schedules at higher costs

Both versions SHALL also be simulated at 10 bps slippage with each of the three schedules.

#### Scenario: More trading costs more

- **WHEN** the daily simulation trades more than the monthly one
- **THEN** its return at 10 bps SHALL include the higher slippage on each of its own orders

### Requirement: Schedule comparison

A succeeded run SHALL report monthly, weekly and daily for both versions with total return, yearly
return, largest drawdown, the return of each half, yearly turnover, number of orders, costs paid and
the total return at 10 bps slippage. It SHALL be information: it SHALL NOT change the decision checks,
and no schedule SHALL be marked as the best.

#### Scenario: Weekly has the highest return

- **WHEN** weekly rebalancing returned more than monthly in a run
- **THEN** the comparison SHALL show both returns, SHALL NOT call either schedule better, and the six
  decision checks SHALL still be based on monthly rebalancing

#### Scenario: Run from before this comparison existed

- **WHEN** a user opens or downloads a run that has no weekly and daily simulations
- **THEN** its result and report SHALL be complete as before and SHALL leave out the comparison

### Requirement: Reading the schedule comparison

The comparison SHALL state that several schedules make a lucky result more likely, and that another
schedule is only worth considering if it returned more than the monthly one in both halves of the
period and at 10 bps slippage.

#### Scenario: Reading the comparison

- **WHEN** a user opens the comparison or its section in the report
- **THEN** this note SHALL be shown with it

### Requirement: Schedules in the report

The report SHALL contain the comparison in its readable summary, and the figures, daily values and
orders of the weekly and daily simulations in its CSV files. Each order SHALL carry its reason. The
rankings file SHALL cover the monthly variants only, and the report SHALL say so.

#### Scenario: Looking up a daily sale

- **WHEN** a user looks up a sale of the daily simulation in the downloaded report
- **THEN** the orders file SHALL show its day, ticker, quantity, price, cost and reason
