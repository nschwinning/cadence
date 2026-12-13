# admin-settings Specification

## Purpose
Let an administrator change platform-wide settings from inside the application, starting with the recommender model, so a provider's model deprecation never requires an environment change and redeploy.

## Requirements

### Requirement: Recommender model platform setting

The system SHALL keep the **recommender model** as an administrator-editable platform setting persisted in the database. The **effective recommender model** SHALL be the stored setting when one exists, otherwise the model configured in the environment. It SHALL be the model used by every platform AI feature that has no model chosen by the caller: a recommendation run that names none, the asset-universe evaluation, the stopped-bot session summary, and the default model of the shared agent factory. A model passed explicitly by a caller (for example a recommendation run's chosen model) SHALL take precedence over the effective recommender model. The effective model SHALL be resolved at the time of each use, so a change takes effect for the next call without a restart.

#### Scenario: Stored setting wins over the environment

- **WHEN** the environment configures model A and an administrator has stored model B
- **THEN** the effective recommender model SHALL be B, and a universe evaluation, a recommendation run without a model, and a stopped-bot summary SHALL all execute on B

#### Scenario: Environment is the fallback

- **WHEN** no setting has been stored
- **THEN** the effective recommender model SHALL be the environment-configured model and its source SHALL be reported as `env`

#### Scenario: Explicit model still wins

- **WHEN** a recommendation run names model C while the effective recommender model is B
- **THEN** the run SHALL execute on C

#### Scenario: Change applies without a restart

- **WHEN** an administrator changes the setting from B to D and a universe evaluation starts afterwards
- **THEN** that evaluation SHALL execute on D

### Requirement: Read the platform settings

The system SHALL expose `GET /admin/settings` returning the effective recommender model, its source (`setting` or `env`), whether that model is retired, and the model catalog with each entry's retired flag. A stored setting that has since become retired SHALL still be reported as the effective model, flagged retired, so the condition is visible rather than silently replaced.

#### Scenario: Report effective model and source

- **WHEN** an administrator reads the settings with a stored non-retired model
- **THEN** the response SHALL carry that model, source `setting`, retired `false`, and the catalog

#### Scenario: Retired effective model is flagged

- **WHEN** the effective recommender model is a retired catalog model
- **THEN** the response SHALL report it with retired `true`

### Requirement: Change the recommender model

The system SHALL let an administrator change the recommender model with `PUT /admin/settings/recommender-model` carrying a `model`. The model SHALL be a catalog member that is not retired; an unknown or retired model SHALL be rejected with 422 and the stored setting SHALL be unchanged. A successful change SHALL persist the setting with the time and the acting user and return the updated settings. The change SHALL NOT alter the model recorded on past recommendation runs, evaluations or summaries.

#### Scenario: Administrator changes the model

- **WHEN** an administrator submits a non-retired catalog model
- **THEN** the setting SHALL be stored, the response SHALL report it with source `setting`, and later calls without an explicit model SHALL use it

#### Scenario: Retired or unknown model rejected

- **WHEN** an administrator submits a retired model or one that is not in the catalog
- **THEN** the system SHALL respond 422 and the stored setting SHALL be unchanged

#### Scenario: Past records keep their model

- **WHEN** the setting is changed after earlier recommendation runs completed
- **THEN** those runs SHALL continue to report the model they ran on

### Requirement: Platform settings are admin-only

Both settings endpoints SHALL be restricted to administrators: any non-administrator caller SHALL receive 403 and no setting SHALL be read or changed on their behalf. The restriction SHALL be enforced by the endpoint itself in addition to the Admin area's route guard, so it holds regardless of how authentication is configured.

#### Scenario: Non-admin cannot change the model

- **WHEN** an authenticated non-administrator calls `PUT /admin/settings/recommender-model`
- **THEN** the system SHALL respond 403 and the setting SHALL be unchanged

#### Scenario: Non-admin cannot read the settings

- **WHEN** an authenticated non-administrator calls `GET /admin/settings`
- **THEN** the system SHALL respond 403

#### Scenario: Administrator is allowed

- **WHEN** an administrator calls either endpoint
- **THEN** the system SHALL serve it
