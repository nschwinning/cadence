# Spec Delta

## ADDED Requirements

### Requirement: Backtests navigation entry

The application shell SHALL show a "Backtests" navigation entry directly after "Orchestrators" only
when the environment status reports backtests as enabled. While the status is unknown or backtests
are disabled, the entry SHALL be hidden and the backtest addresses SHALL show the not-available
message instead of a backtest view.

#### Scenario: Enabled

- **WHEN** a user opens the application in a deployment with backtests enabled
- **THEN** the sidebar SHALL show "Backtests" directly after "Orchestrators"

#### Scenario: Disabled

- **WHEN** a user opens the application in a deployment with backtests disabled
- **THEN** the sidebar SHALL NOT show "Backtests"

#### Scenario: Direct address while disabled

- **WHEN** a user opens a backtest address in a deployment with backtests disabled
- **THEN** the shell SHALL say that backtests are not available here

### Requirement: Backtest list and start form

The Backtests view SHALL list the user's runs with start time, status, period, bar sizes, number of
stocks and presets, and the best combination of the selection period with its test result. It SHALL offer a form to start
a run with sensible defaults, and actions to cancel or delete a run. Deleting SHALL ask for
confirmation. Progress SHALL update without a reload.

#### Scenario: Start a run

- **WHEN** a user submits the form
- **THEN** the new run SHALL appear in the list and show its progress

#### Scenario: Rejected run

- **WHEN** the system rejects the run's settings
- **THEN** the form SHALL show the reason and keep the entries

### Requirement: Backtest comparison view

A run's view SHALL show its settings, the limits of the results, and a table of all combinations
ranked by the selection period, with selection and test figures and the buy-and-hold comparison
side by side. The table SHALL be filterable by bar size. The view SHALL offer the report download
once the run has succeeded.

#### Scenario: Compare bar sizes

- **WHEN** a user opens a run with one preset on three bar sizes
- **THEN** the table SHALL show three rows with their selection and test returns

#### Scenario: Download the report

- **WHEN** a user selects "Download report" on a succeeded run
- **THEN** the browser SHALL save the run's ZIP file

### Requirement: Backtest result view

Selecting a combination SHALL open its result with the figures of both periods, a chart of its daily
value against both buy-and-hold lines with the two periods marked, a summary per stock, and the
trades with entry, exit, reason and result.

#### Scenario: Drill down to trades

- **WHEN** a user selects a combination and then one of its stocks
- **THEN** the view SHALL show that stock's trades with exit reason and result
