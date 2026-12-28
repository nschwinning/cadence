# Spec Delta

## ADDED Requirements

### Requirement: Backtests availability in the environment status

The reported environment SHALL state whether backtests are enabled in this deployment, taken from
the `BACKTESTS_ENABLED` setting. The user interface SHALL rely on this value and SHALL NOT need a
setting of its own.

#### Scenario: QA with backtests

- **WHEN** a deployment has `BACKTESTS_ENABLED` set to `true`
- **THEN** its environment status SHALL report backtests as enabled

#### Scenario: Setting missing

- **WHEN** a deployment does not set `BACKTESTS_ENABLED`
- **THEN** its environment status SHALL report backtests as disabled
