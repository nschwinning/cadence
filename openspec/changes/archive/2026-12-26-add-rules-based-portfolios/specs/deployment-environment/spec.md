# Spec Delta

## ADDED Requirements

### Requirement: Rules-based portfolios availability in the environment status

The reported environment SHALL state whether this deployment offers rules-based portfolios: only when
`RULES_PORTFOLIOS_ENABLED` is on and the deployment trades paper money. The user interface SHALL rely on
this value and SHALL NOT need a setting of its own.

#### Scenario: QA with rules-based portfolios

- **WHEN** a paper-money deployment has `RULES_PORTFOLIOS_ENABLED` set to `true`
- **THEN** its environment status SHALL report rules-based portfolios as offered

#### Scenario: Production

- **WHEN** a live-money deployment has `RULES_PORTFOLIOS_ENABLED` set to `true` by mistake
- **THEN** its environment status SHALL report rules-based portfolios as not offered
