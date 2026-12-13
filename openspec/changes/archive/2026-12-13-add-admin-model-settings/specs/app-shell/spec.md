## ADDED Requirements

### Requirement: Admin recommender model card

The Admin page SHALL include a "Recommender model" card, visible only to administrators, that shows the effective recommender model by display name together with its source (admin setting or environment default), and lets the administrator choose a different model from a select of the non-retired catalog models and save it. While saving, the control SHALL show progress; on failure it SHALL show an error and keep the previous value. When the effective recommender model is retired the card SHALL show a prominent warning explaining that recommendation runs without a chosen model, the universe evaluation and bot summaries will fail until a different model is saved.

#### Scenario: Card shows the effective model and source

- **WHEN** an administrator opens the Admin page
- **THEN** the card SHALL show the effective model's name and whether it comes from the admin setting or the environment

#### Scenario: Save a new model

- **WHEN** the administrator selects a non-retired model and saves
- **THEN** the app SHALL send the change, show the new model as effective with source admin setting, and refresh the Health data

#### Scenario: Retired models are not selectable

- **WHEN** the select is opened
- **THEN** it SHALL NOT offer retired models

#### Scenario: Retired effective model warns

- **WHEN** the effective recommender model is retired
- **THEN** the card SHALL show the warning

#### Scenario: Non-admin does not see the card

- **WHEN** a non-administrator uses the app
- **THEN** the Admin page and its recommender-model card SHALL NOT be available to them

### Requirement: Health warnings for the recommender model and retired orchestrators

For an administrator, the Dashboard Health section SHALL show a warning when the effective recommender model is retired, naming the model and linking to the Admin recommender-model card, and Health SHALL NOT read "All healthy" while it is outstanding. The Health retired-model list SHALL include orchestrators, labelled as orchestrators, and the existing "Migrate to…" action for a retired model SHALL move both the portfolios and the orchestrators on it.

#### Scenario: Retired recommender model warned to admin

- **WHEN** an administrator views Health while the effective recommender model is retired
- **THEN** a warning naming the model SHALL appear with a link to the Admin card, and Health SHALL NOT state "All healthy"

#### Scenario: Orchestrator listed and migrated

- **WHEN** an orchestrator runs on a retired model and the user migrates that model to another
- **THEN** the orchestrator SHALL be listed before and no longer listed after the migration

### Requirement: Switch an orchestrator's AI model from its detail view

The orchestrator detail view SHALL show the orchestrator's model and, for a user who may act on it and while it is not archived, let them choose a different non-retired model and apply it. Retired models SHALL NOT be selectable (the current model stays shown, labelled retired, if it is one). The view SHALL show progress while applying and an error if the change fails, and SHALL be read-only for archived orchestrators and for users who may not act on it.

#### Scenario: Change the model

- **WHEN** the owner selects a different non-retired model and confirms
- **THEN** the app SHALL send the change and show the new model

#### Scenario: Read-only when not allowed

- **WHEN** the orchestrator is archived or the viewer may not act on it
- **THEN** the model SHALL be shown without a selector

#### Scenario: Failure shown

- **WHEN** the change is rejected
- **THEN** an error SHALL be shown and the previous model kept
