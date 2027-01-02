## MODIFIED Requirements

### Requirement: Recommender model health in the overview

For an administrator caller, the overview's automation/health data SHALL report whether the effective recommender model is retired, together with the model id, so the Health section can warn that platform AI features (recommendation runs without a chosen model, bot summaries) will fail until it is changed. Non-administrators SHALL receive no recommender-model information (the field SHALL be absent or null) and SHALL be unaffected by the condition.

#### Scenario: Retired recommender model reported to an admin

- **WHEN** an administrator loads the overview while the effective recommender model is retired
- **THEN** the health data SHALL include that model id flagged retired

#### Scenario: Healthy recommender model

- **WHEN** the effective recommender model is not retired
- **THEN** the health data SHALL report no recommender-model problem

#### Scenario: Non-admin sees nothing

- **WHEN** a non-administrator loads the overview
- **THEN** no recommender-model information SHALL be included
