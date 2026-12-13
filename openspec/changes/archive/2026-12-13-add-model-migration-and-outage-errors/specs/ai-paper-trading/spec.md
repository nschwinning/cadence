## MODIFIED Requirements

### Requirement: Brokerage abstraction with paper/live and offline modes

The system SHALL access the brokerage through a single abstraction exposing account information, positions, quotes, order submission, order status, and a market-open check. Whether it targets the paper or live brokerage endpoint SHALL be determined by configuration, defaulting to paper. The system SHALL support an offline mode (selectable by configuration) that simulates the brokerage without any network calls, for local development and tests. Brokerage HTTP calls SHALL use a short connect timeout, and after a connection failure the system SHALL fail further brokerage calls immediately for a short cool-down window rather than letting each call wait out its own timeout; a successful call SHALL end the cool-down. Errors answered by the brokerage itself (for example a rejected order) SHALL NOT start the cool-down.

#### Scenario: Paper mode by default

- **WHEN** no live mode is configured
- **THEN** the system SHALL direct all brokerage calls to the paper trading endpoint

#### Scenario: Offline mode

- **WHEN** offline brokerage mode is enabled
- **THEN** the system SHALL satisfy account, position, quote, and order operations without external network calls

#### Scenario: Missing credentials

- **WHEN** live/paper mode is active but brokerage credentials are absent
- **THEN** the system SHALL fail the operation with a clear error rather than sending an unauthenticated request

#### Scenario: Connection failure fails fast afterwards

- **WHEN** a brokerage call fails to connect and another brokerage call is made within the cool-down window
- **THEN** the second call SHALL fail immediately with a brokerage-unreachable error without attempting a network connection

#### Scenario: Recovery after the cool-down

- **WHEN** the cool-down window has elapsed and the brokerage is reachable again
- **THEN** the next call SHALL be attempted normally and, on success, normal operation SHALL resume

#### Scenario: Brokerage rejection does not start the cool-down

- **WHEN** the brokerage answers a call with an error status
- **THEN** subsequent calls SHALL still be attempted normally

### Requirement: AI model catalog

The system SHALL offer a fixed, server-defined catalog of AI models that a paper-trading session's AI runs can execute on. Each catalog entry SHALL have a stable identifier used to reference it from a session and from a run, a human-readable display name, and a **retired** flag. A retired model remains in the catalog so existing sessions and history that reference it stay valid, but SHALL NOT be selectable for a new build or as a migration target. A client SHALL be able to read the catalog so it can present the available models for selection. A session (and any AI run) SHALL reference a model only by a catalog identifier; a value outside the catalog SHALL be rejected. The catalog SHALL include the system's currently configured default model, which SHALL NOT be retired and is the model used when a build does not select one.

#### Scenario: Read the model catalog

- **WHEN** a client requests the AI model catalog
- **THEN** the system SHALL return the catalog entries, each with its stable identifier, display name and retired flag

#### Scenario: Catalog includes the configured default model

- **WHEN** a client reads the AI model catalog
- **THEN** the catalog SHALL include the system's configured default model as a selectable, non-retired entry

#### Scenario: Retired model is not selectable for a build

- **WHEN** a build names a retired model
- **THEN** the system SHALL reject the request

### Requirement: AI runs execute on the session's frozen model

The system SHALL run a session's AI reasoning — both the opening allocation and every later rebalance — on the model frozen on the session at build time, rather than on a single global model. When a session has no usable frozen model (for example a legacy row somehow missing the value), the system SHALL fall back to the configured default model. The session's model SHALL change only through an explicit model change or migration (see "Change a session's AI model" and "Migrate sessions off a retired model"), never implicitly, so that a session's results remain attributable to the model that actually produced them.

#### Scenario: Rebalance uses the session's frozen model

- **WHEN** an opening allocation or a daily rebalance runs for a session whose frozen model differs from the configured default
- **THEN** the AI reasoning for that run SHALL execute on the session's frozen model, not the configured default

#### Scenario: Fallback when a session has no frozen model

- **WHEN** an AI run is triggered for a session whose frozen model is absent
- **THEN** the system SHALL execute the run on the configured default model rather than failing

#### Scenario: Model never changes implicitly

- **WHEN** a run for a session fails because its model is unavailable at the provider
- **THEN** the system SHALL NOT change the session's model automatically

## ADDED Requirements

### Requirement: Change a session's AI model

The system SHALL let a client change the AI model of a non-archived paper-trading session to any non-retired model in the catalog. Changing the model SHALL affect only the session's subsequent AI runs and SHALL NOT alter its trades, positions, value snapshots, or the model recorded on past runs. A request for an unknown session SHALL fail as not found; a target outside the catalog or retired, or a request for an archived session, SHALL be rejected leaving the session unchanged.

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

### Requirement: Migrate sessions off a retired model

The system SHALL let a client move all of their non-archived paper-trading sessions currently on a given model to a different non-retired catalog model in one request, returning which sessions were migrated. The operation SHALL be limited to sessions the caller may act on, SHALL reject a retired or identical target, and SHALL be a no-op returning an empty result when no session is on the source model.

#### Scenario: Bulk migrate

- **WHEN** a client migrates from `gpt-5-mini` to a non-retired model and two of their active sessions use `gpt-5-mini`
- **THEN** both sessions SHALL be updated to the target model and their ids returned

#### Scenario: Other sessions untouched

- **WHEN** a bulk migration runs
- **THEN** sessions on other models, archived sessions, and sessions the caller cannot act on SHALL be unchanged

#### Scenario: Nothing to migrate

- **WHEN** no active session of the caller uses the source model
- **THEN** the system SHALL return an empty result and change nothing
