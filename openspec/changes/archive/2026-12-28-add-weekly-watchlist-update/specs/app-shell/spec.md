# Spec Delta

## ADDED Requirements

### Requirement: Weekly update on the Watchlist page

The Watchlist page SHALL show the target size in percent and as a number of stocks, the current size, and
the last update with its date, the added and removed stocks and their reasons, or its error. An
administrator SHALL be able to set, change and turn off the target there; other users SHALL only see it.
Before a target is saved, the page SHALL say that portfolios sell removed stocks right away. A stock being
removed SHALL be marked in the table.

#### Scenario: Administrator enters a target

- **WHEN** an administrator enters 10% with 135 universe assets
- **THEN** the page SHALL show that this means 14 stocks and that portfolios sell removed stocks right away

#### Scenario: Other user

- **WHEN** a user without the admin role opens the page
- **THEN** the page SHALL show the target and the last update without a way to change the target

#### Scenario: No target

- **WHEN** no target is set
- **THEN** the page SHALL say that the weekly update is off

#### Scenario: Failed update

- **WHEN** the last update failed
- **THEN** the page SHALL show that it failed and why

### Requirement: Watchlist removals on the portfolio page

The portfolio detail page SHALL label a trade and a run caused by the removal of a watchlist stock as
"Watchlist removal", distinct from rebalances and stop-losses.

#### Scenario: Sale after a removal

- **WHEN** a user views a portfolio that sold a stock removed from the watchlist
- **THEN** the trade and the run SHALL be labelled "Watchlist removal"
