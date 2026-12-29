# Spec Delta

## ADDED Requirements

### Requirement: No stock runs for the universe while a target is set

While a target number of universe stocks is set, the system SHALL reject a request for a universe-targeted
run that includes stocks or names no category, with 409 and a message that names the monthly update as the
reason, and SHALL NOT create a run. Runs for crypto only SHALL stay possible. A run that started before the
target was set SHALL finish.

#### Scenario: Stocks requested

- **WHEN** an administrator requests a universe run for stocks while the target is 130
- **THEN** the system SHALL answer 409 and SHALL NOT create a run

#### Scenario: Crypto only

- **WHEN** an administrator requests a universe run for crypto while the target is 130
- **THEN** the system SHALL queue the run

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off and requests a universe run for stocks
- **THEN** the system SHALL queue the run
