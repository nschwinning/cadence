## ADDED Requirements

### Requirement: Change an orchestrator's AI model

The system SHALL let a client who may act on an orchestrator change its AI model with `PUT /bot-orchestrators/{id}/model` carrying a `model`, under the same ownership and acting rules as stopping or archiving it. The model SHALL be a catalog member that is not retired; an unknown or retired model, or an archived orchestrator, SHALL be rejected without changing anything. A successful change SHALL apply to the orchestrator's subsequent decision runs; decision runs already recorded SHALL keep the model they ran on, and the change SHALL NOT invoke any AI model, start a run, or touch the orchestrator's bots or capital.

#### Scenario: Owner changes the model

- **WHEN** the owner of an active orchestrator submits a non-retired catalog model
- **THEN** the orchestrator's model SHALL become that model and its next decision run SHALL execute on it, without invoking any AI model during the change

#### Scenario: Retired or unknown model rejected

- **WHEN** a client submits a retired model or one that is not in the catalog
- **THEN** the system SHALL reject the request and the orchestrator's model SHALL be unchanged

#### Scenario: Archived orchestrator refused

- **WHEN** a client changes the model of an archived orchestrator
- **THEN** the system SHALL reject the request

#### Scenario: Past runs keep their model

- **WHEN** the model is changed after earlier decision runs
- **THEN** those runs SHALL continue to report the model they ran on

#### Scenario: Another user's orchestrator

- **WHEN** a user who does not own the orchestrator attempts the change
- **THEN** the system SHALL refuse it under the same rules that govern stopping it

### Requirement: Orchestrators migrate off a retired model

The operation that migrates sessions off a retired model SHALL also move every non-archived orchestrator, within the same owner scope, whose model equals the source model to the target model, in the same operation, and SHALL report the migrated orchestrator ids alongside the migrated session ids. The target SHALL be validated once under the existing rules (non-retired catalog model, different from the source). Archived orchestrators SHALL be left unchanged.

#### Scenario: One operation moves portfolios and orchestrators

- **WHEN** a client migrates model M to model T while one portfolio and one orchestrator in scope run on M
- **THEN** both SHALL be on T afterwards and both ids SHALL be reported

#### Scenario: Out-of-scope and archived orchestrators untouched

- **WHEN** a non-admin migrates model M while another user's orchestrator, or an archived one, is on M
- **THEN** those orchestrators SHALL be unchanged
