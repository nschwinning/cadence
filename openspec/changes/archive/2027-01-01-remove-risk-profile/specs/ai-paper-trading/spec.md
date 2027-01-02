## ADDED Requirements

### Requirement: AI portfolios have no risk setting

The system SHALL NOT offer, store or return a risk setting for a portfolio, and no prompt of an AI portfolio
SHALL name one. This SHALL also apply to portfolios built before the setting was removed. For that purpose the
words about it SHALL be removed once from every stored prompt version, while every session keeps its frozen
version number. Existing portfolio names SHALL stay unchanged.

#### Scenario: Build a portfolio

- **WHEN** a user builds an AI portfolio
- **THEN** no risk setting SHALL be asked for
- **AND** the generated name SHALL consist of an adjective and a surname, without a prefix

#### Scenario: Older client

- **WHEN** a build request still contains `risk_profile`
- **THEN** the value SHALL be ignored and the portfolio SHALL be built

#### Scenario: Portfolio that was built as aggressive

- **WHEN** a portfolio that was built as aggressive is rebalanced
- **THEN** the AI SHALL get the prompt of the session's frozen version without any words about a risk profile
- **AND** the signals, guardrails and stop-loss of the portfolio SHALL apply as before

#### Scenario: Prompt with an unknown wording

- **WHEN** the setting is removed and a stored prompt version would still name the risk profile afterwards
- **THEN** the migration SHALL stop with the kind and version of that prompt and SHALL change nothing

## MODIFIED Requirements

### Requirement: Build an AI portfolio and execute it as paper trades

The system SHALL accept a request to build an AI portfolio over the current asset universe and an amount of capital to allocate, with options for an **asset scope** selecting which asset types the portfolio may hold: stocks only, crypto only, or both, whether the portfolio **uses the technical-indicator trend strategy** (an opt-in that defaults to off when not specified), whether the portfolio **uses company fundamentals** (an opt-in that defaults to off when not specified), whether the portfolio **enables an automatic hard stop-loss** (an opt-in that defaults to off when not specified) together with a **stop-loss threshold percentage** (defaulting to a configured default when the stop-loss is enabled without an explicit threshold), whether the portfolio **enables portfolio risk guardrails** (an opt-in that defaults to off when not specified) together with the guardrail parameters — a **maximum percentage per asset**, a **maximum percentage per asset class**, a **minimum number of positions**, and a **maximum invested percentage** (cash buffer) — each defaulting to a configured default when the guardrails are enabled without an explicit value, an optional **benchmark index** (from the fixed benchmark catalog) the session's performance is compared against, and an optional **AI model** (from the fixed model catalog) the session's AI runs execute on. The request MAY carry a **rebalance-cadence** option selecting how often the session is automatically rebalanced — daily, weekly, or monthly — defaulting to daily when not specified; it SHALL NOT accept an option to disable rebalancing entirely: every built session SHALL be enrolled in rebalancing (the scheduling mode), because rebalancing is the mandatory operating mode for AI-managed portfolios. The selected cadence SHALL be persisted (frozen) with the session so every later automated rebalance for the session follows it; a session with no persisted cadence (for example one built before this option existed) SHALL be treated as daily. The asset scope SHALL default to both (the whole supported universe) when not specified, the allocated capital SHALL default to a configured default amount, the benchmark SHALL default to a configured default benchmark (S&P 500) when not specified, and the model SHALL default to the configured default model when not specified. A benchmark selection outside the catalog SHALL be rejected. A model selection outside the model catalog SHALL be rejected. The request SHALL NOT accept a candidate ticker list. The request MAY carry the guardrail parameters described above; it SHALL NOT accept any other per-position allocation cap. The selected asset scope SHALL be persisted with the session so that later automated rebalances honour the same scope. The selected technical-indicator opt-in SHALL be persisted (frozen) with the session so that later automated rebalances apply the same choice; a session with no persisted opt-in (for example one built before this option existed) SHALL be treated as opted out. The selected company-fundamentals opt-in SHALL be persisted (frozen) with the session so that later automated rebalances apply the same choice; a session with no persisted fundamentals opt-in (for example one built before this option existed) SHALL be treated as opted out. The selected stop-loss opt-in and, when enabled, its threshold percentage SHALL be persisted (frozen) with the session so the automatic stop-loss applies for the session's lifetime; a session with no persisted stop-loss setting (for example one built before this option existed) SHALL be treated as having the stop-loss disabled. The selected risk-guardrail opt-in and, when enabled, its parameters (maximum per asset, maximum per asset class, minimum number of positions, maximum invested percentage) SHALL be persisted (frozen) with the session so the same guardrails apply for the session's lifetime; a session with no persisted guardrail setting (for example one built before this option existed) SHALL be treated as having the guardrails disabled. The selected benchmark SHALL be persisted with the session so the session can be compared against that benchmark over its lifetime. The selected model SHALL be persisted (frozen) with the session so every AI run for the session executes on that single model over its lifetime. The request SHALL be processed in the background and SHALL return immediately with an event identifier for polling.

Execution SHALL create a portfolio **with a generated distinct name** and a paper-trading session shell carrying the frozen options above, and SHALL place **no** opening orders and SHALL NOT trigger any inline rebalance. The newly built session SHALL hold 100% cash (equal to its allocated capital) until its **first scheduled daily rebalance**, which produces the session's opening allocation through the standard rebalance path (see "Opening allocation runs on the first scheduled daily rebalance"). The opening allocation SHALL therefore be governed by the rebalance requirements: assembling the candidate universe restricted to the session's asset scope; **when the session opts into the technical-indicator trend strategy**, restricting candidates to assets whose latest stored technical-indicator snapshot passes the deterministic uptrend trend gate (dropping those that fail or have no snapshot) and annotating the survivors with their trend indicators, so a portfolio is only ever initialised with assets in a confirmed uptrend, while **a session that does not opt in** has no trend gate applied and every in-scope candidate presented without indicator annotations; **when the session opted into company fundamentals**, attaching the fundamentals block; AI research and discovery of assets not currently in the universe (bounded by a configured per-run limit, rejecting a discovered asset whose category falls outside the selected asset scope); **when the guardrails are enabled, deterministically enforcing them on the target-weight vector before sizing** so that no single holding exceeds the maximum-per-asset cap, no asset class exceeds the maximum-per-class cap, and the total invested fraction does not exceed the maximum invested percentage (excess weight redistributed proportionally to holdings still below their caps, any shortfall held as cash) — the deterministic enforcement is the guarantee and the caps given to the AI are advisory only; reserving a cash buffer; redeploying unexecutable target weight across the executable targets; sizing each position against the session's current value (equal to the allocated capital when there are no open positions yet) and a current quote; submitting the buy orders through the brokerage; and recording each executed trade and a run summary. The minimum-number-of-positions guardrail SHALL NOT be enforced by fabricating holdings the AI did not pick: it is applied as an AI instruction plus the diversification floor implied by the maximum-per-asset cap, and when the AI returns fewer holdings than the configured minimum the shortfall SHALL be recorded as a guardrail observation on the run rather than causing the allocation to fail. The AI SHALL produce long-only target holdings whose allocations are fractions in [0, 1] that sum to approximately 1.0 (an allocation of ~0 excludes a holding). The generated portfolio name SHALL be human-friendly and SHALL be distinct from the names of existing portfolios, so that portfolios and their sessions can be told apart. The AI's research SHALL be cost-bounded per run by a configured maximum number of reasoning turns and a hard cap on the number of web searches.

#### Scenario: Queue a build

- **WHEN** a client requests an AI portfolio build while the asset universe is non-empty
- **THEN** the system SHALL create a build event, start background processing, and respond with the event id and a running status

#### Scenario: Empty universe rejected

- **WHEN** a client requests an AI portfolio build while the asset universe is empty
- **THEN** the system SHALL reject the request rather than starting a build

#### Scenario: Build executes

- **WHEN** the background build runs
- **THEN** the system SHALL create the portfolio and the paper-trading session shell, place no opening orders, trigger no inline rebalance, and mark the build event succeeded (or failed with the reason); the opening trades SHALL instead be produced by the session's first scheduled daily rebalance

#### Scenario: Build always enrolls the session in daily rebalancing

- **WHEN** a client requests an AI portfolio build
- **THEN** the resulting session SHALL be enrolled in daily rebalancing, with the request offering no option to opt out of it

#### Scenario: Build assigns a distinct portfolio name

- **WHEN** the background build creates the portfolio
- **THEN** the system SHALL assign a generated, human-friendly name that differs from the names of existing portfolios

#### Scenario: Default capital and scope

- **WHEN** a client requests a build without specifying allocated capital or asset scope
- **THEN** the system SHALL use the configured default capital amount and an asset scope of both (stocks and crypto)

#### Scenario: Default benchmark

- **WHEN** a client requests a build without specifying a benchmark
- **THEN** the system SHALL persist the configured default benchmark (S&P 500) as the session's benchmark

#### Scenario: Build persists a chosen benchmark

- **WHEN** a client requests a build selecting a benchmark from the catalog
- **THEN** the system SHALL persist that benchmark with the created session

#### Scenario: Default model

- **WHEN** a client requests a build without specifying a model
- **THEN** the system SHALL persist the configured default model as the session's frozen model

#### Scenario: Build persists a chosen model

- **WHEN** a client requests a build selecting a model from the model catalog
- **THEN** the system SHALL persist that model (frozen) with the created session so every AI run for the session uses it

#### Scenario: Build rejects an unknown model

- **WHEN** a client requests a build with a model identifier that is not in the model catalog
- **THEN** the system SHALL reject the request rather than starting a build

#### Scenario: Stop-loss disabled by default

- **WHEN** a client requests a build without enabling the stop-loss
- **THEN** the system SHALL persist the session with the automatic stop-loss disabled

#### Scenario: Build persists the stop-loss setting

- **WHEN** a client requests a build enabling the stop-loss, optionally with a threshold percentage
- **THEN** the system SHALL persist the stop-loss as enabled on the created session, using the given threshold or the configured default when none is given

#### Scenario: Fundamentals disabled by default

- **WHEN** a client requests a build without enabling company fundamentals
- **THEN** the system SHALL persist the session with company fundamentals disabled and its rebalances SHALL present no fundamentals block to the AI

#### Scenario: Build persists the fundamentals setting

- **WHEN** a client requests a build enabling company fundamentals
- **THEN** the system SHALL persist company fundamentals as enabled on the created session so later rebalances attach the fundamentals block when the session's frozen prompt version supports it

#### Scenario: Guardrails disabled by default

- **WHEN** a client requests a build without enabling the risk guardrails
- **THEN** the system SHALL persist the session with the risk guardrails disabled and SHALL apply no allocation caps during the opening allocation

#### Scenario: Build persists the guardrail settings

- **WHEN** a client requests a build enabling the risk guardrails, optionally with parameters
- **THEN** the system SHALL persist the guardrails as enabled on the created session, using the given maximum-per-asset, maximum-per-class, minimum-positions, and maximum-invested values or the configured defaults when any is not given

#### Scenario: Build clamps an over-cap holding

- **WHEN** a build with guardrails enabled has its opening allocation receive AI target allocations in which a single holding exceeds the maximum-per-asset cap
- **THEN** the system SHALL reduce that holding to the cap and redistribute the excess weight to the remaining holdings still below their caps before sizing the positions

#### Scenario: Build caps an over-concentrated asset class

- **WHEN** a build with guardrails enabled has its opening allocation receive AI target allocations whose combined weight in one asset class exceeds the maximum-per-class cap
- **THEN** the system SHALL reduce that class's combined weight to the cap and redistribute the excess to holdings in other classes still below their caps before sizing

#### Scenario: Build holds back a cash buffer

- **WHEN** a build with guardrails enabled has a maximum invested percentage below 100%
- **THEN** the opening allocation SHALL scale the target weights so the total invested does not exceed the maximum invested percentage and SHALL leave the remainder as cash

#### Scenario: Build records a minimum-positions shortfall without fabricating holdings

- **WHEN** a build with guardrails enabled has its opening allocation receive AI target allocations containing fewer holdings than the configured minimum number of positions
- **THEN** the system SHALL NOT invent additional holdings and SHALL record the shortfall as a guardrail observation on the run while completing the opening allocation with the AI's holdings (after clamping)

#### Scenario: Scope restricts the candidate universe

- **WHEN** a build requests an asset scope of stocks only (or crypto only)
- **THEN** the opening allocation SHALL be given only universe assets whose category matches the scope, and the resulting portfolio SHALL contain only assets of the selected type

#### Scenario: Build opts out of the trend strategy by default

- **WHEN** a client requests a build without specifying the technical-indicator opt-in
- **THEN** the system SHALL persist the session as opted out, and the opening allocation SHALL NOT apply the trend gate and SHALL present every in-scope candidate to the AI without indicator annotations

#### Scenario: Trend gate restricts the candidate universe

- **WHEN** a build that opted into the technical-indicator trend strategy has its opening allocation assemble the candidate universe
- **THEN** the system SHALL present to the AI only in-scope candidates whose latest indicator snapshot passes the uptrend gate (dropping those that fail or have no snapshot), so the initial portfolio only enters trend-confirmed assets

#### Scenario: AI discovers a new asset

- **WHEN** the AI proposes a holding whose ticker is not in the current universe and whose category is within the selected asset scope
- **THEN** the system SHALL attempt to add that asset to the universe (up to the configured per-run limit) and SHALL still include the ticker in the portfolio and its trades even if the add fails

#### Scenario: AI discovers an out-of-scope asset

- **WHEN** the AI proposes a holding whose category falls outside the selected asset scope
- **THEN** the system SHALL reject that asset — neither adding it to the universe nor trading it — while continuing the rest of the opening allocation

#### Scenario: Position too small to trade

- **WHEN** an allocation buys less than one whole share at the current quote
- **THEN** the system SHALL skip that position without failing the whole opening allocation and SHALL record it as not executed

#### Scenario: Build persists a chosen rebalance cadence

- **WHEN** a client requests a build selecting a weekly or monthly cadence
- **THEN** the system SHALL persist that cadence (frozen) with the created session so later rebalances follow it

#### Scenario: Default rebalance cadence

- **WHEN** a client requests a build without specifying a cadence
- **THEN** the system SHALL persist a daily cadence

### Requirement: Versioned rebalancing prompt stored in the database

The AI rebalance flow SHALL obtain its prompt from a versioned prompt record
persisted in the database rather than from a value hardcoded in application code.
A prompt record SHALL comprise two parts: the agent **instructions** (the system
persona and requirements) and the run **input template** (the per-run message the
agent is given), each stored as a text template that preserves the runtime
placeholders the flow fills in (the reasoning/discovery caps in the instructions;
the current holdings, account summary, and candidate universe in
the input template).

Prompt records SHALL be append-only and identified by a monotonically increasing
integer version. The **active** prompt SHALL be the record with the highest
version. Each AI-managed paper-trading session SHALL **freeze** a rebalance prompt
version: when the session is built, the version that is active at that time SHALL
be captured and stored on the session as a required (non-nullable) value, and
every subsequent rebalance for that session SHALL use that frozen version — not
whatever is active later — so that adding a newer prompt version does not change
the behavior of sessions already built. Existing sessions that predate per-session
freezing SHALL be migrated to the highest prompt version that exists at migration
time, so that every session has a frozen version and no runtime fallback is
required. When a rebalance runs, the system SHALL load the session's frozen prompt
version, fill its placeholders with the run's values, and use the result as the
agent's instructions and input; the rendered values SHALL be identical to those
produced by the previously hardcoded prompt for the same inputs. If the frozen
prompt version cannot be found in the database, the rebalance SHALL fail with a
clear error rather than running against an empty prompt.

The initial deploy SHALL seed version 1 with the prompt text that is in use at
the time versioning was introduced, so that behavior is unchanged on first run.
Adding a new prompt version (a new record with a higher version) SHALL change the
prompt used by sessions built **after** it becomes active, without any code
change, while leaving already-built sessions on their frozen version. The frozen
version SHALL be observable on the session's read model. This requirement covers
the rebalance prompt only; the AI build prompt is unaffected.

#### Scenario: A session freezes the active version at build time

- **WHEN** an AI build creates a paper-trading session and version N is the active
  rebalance prompt
- **THEN** the system SHALL store N as the session's frozen rebalance prompt
  version
- **AND** the frozen version SHALL be readable on the session's read model

#### Scenario: Rebalance uses the session's frozen version

- **WHEN** an AI rebalance runs for a session whose frozen prompt version is N
- **AND** newer prompt versions exist
- **THEN** the system SHALL use version N as the rebalance prompt
- **AND** SHALL fill its placeholders with the run's holdings,
  account summary, and candidate universe before invoking the agent

#### Scenario: Rebalance uses the active (highest-version) prompt

- **WHEN** existing sessions are migrated to per-session freezing
- **THEN** each session SHALL be frozen to the highest prompt version that exists
  at migration time
- **AND** subsequent rebalances for those sessions SHALL use that frozen version

#### Scenario: A newer version supersedes the previous prompt

- **WHEN** a new prompt record is added with a version higher than the current
  active version
- **THEN** sessions built after it becomes active SHALL freeze and use the new
  record's instructions and input template
- **AND** sessions already built SHALL keep using their frozen version
- **AND** the previous version SHALL remain stored and unchanged

#### Scenario: Seeded first version preserves current behavior

- **WHEN** prompt versioning is first deployed and no prompt has been edited
- **THEN** the active prompt SHALL be the seeded version 1
- **AND** the instructions and input it produces for a given run SHALL match the
  text the previously hardcoded prompt produced for the same inputs

#### Scenario: No prompt available

- **WHEN** an AI rebalance runs and the session's frozen prompt version cannot be
  found in the database
- **THEN** the system SHALL fail the rebalance with an explicit error indicating
  the rebalance prompt is missing
- **AND** SHALL NOT invoke the agent with an empty prompt
