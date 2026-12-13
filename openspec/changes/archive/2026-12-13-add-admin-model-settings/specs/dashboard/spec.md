## ADDED Requirements

### Requirement: Recommender model health in the overview

For an administrator caller, the overview's automation/health data SHALL report whether the effective recommender model is retired, together with the model id, so the Health section can warn that platform AI features (recommendation runs without a chosen model, universe evaluation, bot summaries) will fail until it is changed. Non-administrators SHALL receive no recommender-model information (the field SHALL be absent or null) and SHALL be unaffected by the condition.

#### Scenario: Retired recommender model reported to an admin

- **WHEN** an administrator loads the overview while the effective recommender model is retired
- **THEN** the health data SHALL include that model id flagged retired

#### Scenario: Healthy recommender model

- **WHEN** the effective recommender model is not retired
- **THEN** the health data SHALL report no recommender-model problem

#### Scenario: Non-admin sees nothing

- **WHEN** a non-administrator loads the overview
- **THEN** no recommender-model information SHALL be included

### Requirement: Retired-model orchestrators in the overview

The overview's retired-model list SHALL include non-archived bot orchestrators, within the caller's owner scope, whose model is retired, each identified by name and model and marked as an orchestrator, alongside the portfolios already listed, so one list drives the migration action for both kinds.

#### Scenario: Orchestrator on a retired model listed

- **WHEN** the caller has an active orchestrator on a retired model
- **THEN** the retired-model list SHALL include it, marked as an orchestrator, with its model

#### Scenario: Migrated orchestrator drops off

- **WHEN** that orchestrator has been migrated to a non-retired model
- **THEN** the next overview SHALL no longer list it
