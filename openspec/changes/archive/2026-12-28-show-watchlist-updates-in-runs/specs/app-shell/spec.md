# Spec Delta

## ADDED Requirements

### Requirement: Watchlist updates in the Runs view

The Runs view SHALL list the weekly watchlist updates among the other runs, sorted by time, each with its
type, status, number of added and removed stocks, and duration. A "Watchlist" filter SHALL show only the
updates. They belong to no user or portfolio, so every signed-in user SHALL see them, whatever the choice
of users, with an empty session and owner.

#### Scenario: All runs

- **WHEN** a user opens the Runs view after a rebalance on Monday and a watchlist update on Tuesday
- **THEN** the update SHALL be listed above the rebalance, and the total SHALL count both

#### Scenario: Only watchlist updates

- **WHEN** a user selects the "Watchlist" filter
- **THEN** only watchlist updates SHALL be listed

#### Scenario: Another filter

- **WHEN** a user selects the "Rebalances" filter
- **THEN** no watchlist update SHALL be listed

### Requirement: Detail view of a watchlist update

A user SHALL be able to open a watchlist update from the Runs view. The detail view SHALL show its time,
status, duration, target size, and the added and the removed stocks with a reason each. For a failed update
it SHALL show the error.

#### Scenario: Stocks changed

- **WHEN** a user opens an update that added 2 stocks and removed 1
- **THEN** the view SHALL show all three with their reasons

#### Scenario: No change

- **WHEN** a user opens a successful update without changes
- **THEN** the view SHALL say that no stock was added or removed

#### Scenario: Failed update

- **WHEN** a user opens a failed update
- **THEN** the view SHALL show that it failed and why

#### Scenario: Unknown update

- **WHEN** a user opens the address of an update that does not exist
- **THEN** the view SHALL say that it could not be loaded and link to the runs

### Requirement: Watchlist tiles next to each other

On wide screens the Watchlist page SHALL show the "Weekly update" and the "Discover emerging companies"
tiles next to each other, and on narrow screens below each other.

#### Scenario: Wide screen

- **WHEN** a user opens the Watchlist page on a desktop screen
- **THEN** both tiles SHALL be in one row above the table

#### Scenario: Phone

- **WHEN** a user opens the Watchlist page on a phone
- **THEN** the tiles SHALL be below each other without horizontal scrolling

### Requirement: Discovery is disabled while a target size is set

While a target size is set, the "Discover emerging companies" tile SHALL stay visible, SHALL NOT accept
input or start a run, and SHALL say that the weekly update fills the watchlist. Setting the target or
turning it off SHALL take effect on the page without a reload. The progress and result of a run that is
already going SHALL stay visible.

#### Scenario: Target is set

- **WHEN** an administrator saves a target of 10%
- **THEN** the tile's inputs and its button SHALL be disabled and the tile SHALL say why

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off
- **THEN** the tile SHALL be usable again

#### Scenario: Empty watchlist with a target

- **WHEN** the watchlist is empty and a target is set
- **THEN** the page SHALL say that the weekly update will fill it instead of pointing to the discovery

## MODIFIED Requirements

### Requirement: Weekly update on the Watchlist page

The Watchlist page SHALL show the target size in percent and as a number of stocks, the current size, and
the last update with its date, the number of added and of removed stocks, or its error, and a link to the
update's detail view. An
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

#### Scenario: Last update changed stocks

- **WHEN** the last update added 2 stocks and removed 1
- **THEN** the page SHALL show both numbers and link to the detail view with the stocks and reasons
