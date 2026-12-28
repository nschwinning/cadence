# Spec Delta

## MODIFIED Requirements

### Requirement: Change a session's asset scope

The system SHALL let a client change a paper-trading session's asset scope at any time to one of the supported scopes: stocks only, crypto only, or both. The new scope SHALL be persisted on the session so that all subsequent behavior keyed off scope — the assets an AI build or rebalance may target and discover, weekend crypto-rebalance selection, and weekend value-snapshot gating — honors the new scope. A rules-based portfolio always holds stocks only, so a request to change its scope SHALL be rejected. A request naming a scope outside the supported set SHALL be rejected and leave the session's scope unchanged. A request to change the scope of an unknown session SHALL fail as not found. Changing a session to the scope it already has SHALL be a successful no-op that neither liquidates holdings nor otherwise alters the session.

When the new scope EXCLUDES the asset class of one or more currently-held positions (a narrowing), the system SHALL immediately liquidate those now-out-of-scope positions as part of the scope change: it SHALL sell each out-of-scope position through the broker, record the resulting trades including the standard per-trade transaction cost (accumulated into the session's total fees like any other trade), close those positions in the session's ledger, and refresh the session's recorded value so the valuation reflects the sales. Positions whose asset class remains within the new scope SHALL NOT be sold. Widening the scope, or any scope change that excludes nothing currently held, SHALL liquidate nothing. When the scope change requires broker access but the broker is unavailable or unreachable, the system SHALL fail the request rather than record a scope change without performing the required liquidation.

#### Scenario: Change the scope

- **WHEN** a client changes an existing session's scope to another supported scope
- **THEN** the system SHALL persist the new scope and subsequent builds, rebalances, weekend crypto selection, and weekend snapshot gating SHALL use it

#### Scenario: Narrowing liquidates out-of-scope holdings

- **WHEN** a client narrows a session's scope so that a currently-held position's asset class is no longer in scope
- **THEN** the system SHALL sell that position through the broker, record the sale with the per-trade transaction cost accumulated into the session's total fees, close it in the ledger, and refresh the session's recorded value

#### Scenario: Widening liquidates nothing

- **WHEN** a client widens a session's scope, or changes it in a way that excludes no currently-held position
- **THEN** the system SHALL persist the new scope and SHALL NOT sell any position

#### Scenario: Unchanged scope is a no-op

- **WHEN** a client changes a session's scope to the scope it already has
- **THEN** the system SHALL succeed without liquidating any holdings or otherwise altering the session

#### Scenario: Unknown session

- **WHEN** a client changes the scope of a session id that does not exist
- **THEN** the system SHALL respond with a not-found error

#### Scenario: Scope outside the supported set

- **WHEN** a client changes a session's scope to a value that is not one of the supported scopes
- **THEN** the system SHALL reject the request and leave the session's scope unchanged

#### Scenario: Broker unavailable during a narrowing

- **WHEN** a narrowing scope change needs to liquidate out-of-scope holdings but the broker is unavailable or unreachable
- **THEN** the system SHALL fail the request rather than persist a scope change without performing the required liquidation

#### Scenario: Rules-based portfolio keeps its scope

- **WHEN** a client changes the scope of a rules-based portfolio
- **THEN** the system SHALL reject the request and SHALL NOT sell any holding

### Requirement: Change a session's AI model

The system SHALL let a client change the AI model of a non-archived AI-managed paper-trading session to any non-retired model in the catalog. Changing the model SHALL affect only the session's subsequent AI runs and SHALL NOT alter its trades, positions, value snapshots, or the model recorded on past runs. A request for an unknown session SHALL fail as not found; a target outside the catalog or retired, or a request for an archived or rules-based session, SHALL be rejected leaving the session unchanged.

#### Scenario: Change the model

- **WHEN** a client changes a session on a retired model to a non-retired catalog model
- **THEN** the system SHALL persist the new model and the session's next run SHALL execute on it

#### Scenario: Past runs keep their model

- **WHEN** a session's model is changed
- **THEN** previously recorded runs SHALL still report the model they ran on

#### Scenario: Retired target rejected

- **WHEN** a client changes a session's model to a retired model
- **THEN** the system SHALL reject the request and leave the session's model unchanged

#### Scenario: Unknown session

- **WHEN** a client changes the model of a session id that does not exist
- **THEN** the system SHALL respond with a not-found error

#### Scenario: Rules-based portfolio has no model

- **WHEN** a client changes the model of a rules-based portfolio
- **THEN** the system SHALL reject the request and leave the session without a model
