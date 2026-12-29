# Spec Delta

## ADDED Requirements

### Requirement: Pinned universe stocks

An administrator SHALL be able to pin and unpin a universe stock, whether a target is set or not. A stock
added by hand while a target number of universe stocks is set SHALL be pinned at once. Stocks that existed
before this change SHALL NOT be pinned. Pinning a stock that is already being removed SHALL be refused.
Assets SHALL report whether they are pinned.

#### Scenario: Pin a stock

- **WHEN** an administrator pins ASML
- **THEN** no universe update SHALL remove it until it is unpinned

#### Scenario: Added by hand with a target

- **WHEN** an administrator adds a stock by ticker while the target is 130
- **THEN** the stock SHALL be pinned

#### Scenario: Added by hand without a target

- **WHEN** an administrator adds a stock by ticker while no target is set
- **THEN** the stock SHALL NOT be pinned

#### Scenario: Already being removed

- **WHEN** an administrator pins a stock that is being removed
- **THEN** the system SHALL answer 409

#### Scenario: Not a universe stock

- **WHEN** an administrator pins a watchlist stock or a crypto asset
- **THEN** the system SHALL answer 422

#### Scenario: Not an administrator

- **WHEN** a user without the admin role pins a stock
- **THEN** the system SHALL answer 403

## MODIFIED Requirements

### Requirement: Delete an asset

The system SHALL allow removal of an asset by its identifier, cascading to its dependent snapshot data. A
bot that trades or traded the asset SHALL NOT prevent the removal.

#### Scenario: Delete an existing asset

- **WHEN** a client deletes an existing asset by id
- **THEN** the system SHALL remove the asset and its snapshots and respond 204

#### Scenario: Asset of a bot

- **WHEN** a client deletes an asset that a running or stopped bot refers to
- **THEN** the system SHALL remove the asset and respond 204, and the bot SHALL stay unchanged
