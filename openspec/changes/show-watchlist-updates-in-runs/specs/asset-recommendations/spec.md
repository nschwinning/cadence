# Spec Delta

## ADDED Requirements

### Requirement: No watchlist run while a target size is set

While a target size of the watchlist is set, the system SHALL reject a request for a watchlist-targeted run
with 409 and a message that names the weekly update as the reason, and SHALL NOT create a run. Universe
runs SHALL stay possible. A run that started before the target was set SHALL finish.

#### Scenario: Target is set

- **WHEN** an administrator requests a watchlist run while the target is 10%
- **THEN** the system SHALL answer 409 and SHALL NOT create a run

#### Scenario: Universe run

- **WHEN** an administrator requests a universe run while the target is 10%
- **THEN** the system SHALL queue the run

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off and requests a watchlist run
- **THEN** the system SHALL queue the run
