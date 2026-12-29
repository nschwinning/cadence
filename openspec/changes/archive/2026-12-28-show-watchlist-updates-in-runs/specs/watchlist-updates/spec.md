# Spec Delta

## MODIFIED Requirements

### Requirement: Record of watchlist updates

The system SHALL store every update with its time, status, target size, the added and removed stocks with a
reason each, and the error of a failed one. Every signed-in user SHALL be able to read the target, the
current size, the last update, the list of all updates, newest first, and each single update.

#### Scenario: Reasons are readable

- **WHEN** a user reads the last update after it removed a stock
- **THEN** the answer SHALL contain the stock and why it was removed

#### Scenario: Older updates

- **WHEN** a user reads the list after three weekly updates
- **THEN** the answer SHALL contain all three, newest first, and their total number

#### Scenario: Unknown update

- **WHEN** a user reads an update that does not exist
- **THEN** the system SHALL answer 404
