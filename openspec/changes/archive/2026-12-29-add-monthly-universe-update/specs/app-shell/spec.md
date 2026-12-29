# Spec Delta

## ADDED Requirements

### Requirement: Monthly update on the Assets page

The Assets page SHALL show the baseline index, the target and current number of stocks, and the last update
with its date, numbers of changes or error, and a link to its detail view. An administrator SHALL be able
to preview a target, save it and turn it off there; other users SHALL only see it. The page SHALL say that
portfolios sell removed stocks right away and when a new target takes effect.

#### Scenario: Save after the preview

- **WHEN** an administrator enters 130
- **THEN** saving SHALL only be possible after the preview for 130 was shown

#### Scenario: Keep a stock

- **WHEN** the preview lists ASML as a stock to remove and the administrator chooses to keep it
- **THEN** the stock SHALL be pinned and the preview SHALL be updated

#### Scenario: Other user

- **WHEN** a user without the admin role opens the page
- **THEN** the page SHALL show the index, the target and the last update without a way to change them

#### Scenario: No target

- **WHEN** no target is set
- **THEN** the page SHALL say that the monthly update is off and SHALL still show the S&P 500 as baseline index

#### Scenario: Failed update

- **WHEN** the last update failed
- **THEN** the page SHALL show that it failed and why

### Requirement: Pins and removals of universe stocks

The asset list SHALL mark pinned stocks and stocks being removed. The detail page of a universe stock
SHALL let an administrator pin and unpin it.

#### Scenario: Pinned stock

- **WHEN** an administrator pins a stock on its detail page
- **THEN** the list SHALL mark it as pinned

#### Scenario: Stock being removed

- **WHEN** a portfolio could not sell a removed stock yet
- **THEN** the list SHALL mark the stock as being removed

### Requirement: Stock recommendations are disabled while a target is set

While a target number of universe stocks is set, the "Recommend assets" tile SHALL NOT let a user choose
stocks and SHALL say that the monthly update adds them. Crypto SHALL stay available. Setting the target or
turning it off SHALL take effect on the page without a reload.

#### Scenario: Target is set

- **WHEN** an administrator saves a target
- **THEN** stocks SHALL be disabled in the tile, crypto SHALL be selectable, and the tile SHALL say why

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off
- **THEN** stocks SHALL be selectable again

### Requirement: Universe updates in the Runs view

The Runs view SHALL list the monthly universe updates among the other runs, sorted by time, each with its
type, status, numbers of added, removed and moved stocks, and duration. A "Universe" filter SHALL show only
them. Every signed-in user SHALL see them, whatever the choice of users, with an empty session and owner.

#### Scenario: All runs

- **WHEN** a user opens the Runs view after a rebalance, a watchlist update and a universe update
- **THEN** all three SHALL be listed by time and the total SHALL count them

#### Scenario: Only universe updates

- **WHEN** a user selects the "Universe" filter
- **THEN** only universe updates SHALL be listed

#### Scenario: Phone

- **WHEN** a user opens the Runs view on a phone
- **THEN** all filters SHALL be reachable and the page SHALL NOT scroll horizontally

### Requirement: Detail view of a universe update

A user SHALL be able to open a universe update from the Runs view. The detail view SHALL show its time,
status, duration and target, and the added, removed and moved stocks with a reason each. For a failed
update it SHALL show the error.

#### Scenario: Stocks changed

- **WHEN** a user opens an update that added 2 stocks, removed 1 and moved 1
- **THEN** the view SHALL show all four with their reasons

#### Scenario: Failed update

- **WHEN** a user opens a failed update
- **THEN** the view SHALL show that it failed and why

#### Scenario: Unknown update

- **WHEN** a user opens the address of an update that does not exist
- **THEN** the view SHALL say that it could not be loaded and link to the runs

### Requirement: Universe removals on the portfolio page

The portfolio detail page SHALL label a trade and a run caused by the removal of a universe stock as
"Universe removal", distinct from watchlist removals, rebalances and stop-losses.

#### Scenario: Sale after a removal

- **WHEN** a user views a portfolio that sold a stock removed from the universe
- **THEN** the trade and the run SHALL be labelled "Universe removal"
