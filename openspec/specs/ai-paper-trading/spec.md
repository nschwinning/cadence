# ai-paper-trading Specification

## Purpose
Lets an AI assemble a portfolio and execute it as simulated (paper) trades on a brokerage, recording the resulting session, trades, and an auditable trail of AI decisions, so a user can watch an AI-managed strategy run against real market prices without risking capital.

## Requirements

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

### Requirement: Poll AI portfolio build status

The system SHALL let a client fetch the status of a build event by its identifier, exposing the run status, the resulting session and portfolio identifiers, the AI's structured output, the actions taken, any error, and a duration. Because a build no longer allocates capital, the build event's actions represent the creation of the portfolio and session shell only; the build SHALL trigger no opening allocation. The opening trades SHALL be recorded on the session's first scheduled daily rebalance run (surfaced in the session's run history), not on the build event.

#### Scenario: Poll a build event

- **WHEN** a client polls a build event id
- **THEN** the system SHALL return the current status and, once finished, the session id, portfolio id, and the actions taken (the creation of the portfolio and session shell)

#### Scenario: Opening trades recorded on the initial rebalance, not the build event

- **WHEN** a client polls a finished build and then, after the session's first scheduled daily rebalance has run, inspects the session's run history
- **THEN** the opening trades SHALL appear on that first scheduled daily rebalance run rather than on the build event's actions

### Requirement: Opening allocation runs on the first scheduled daily rebalance

A build SHALL create the portfolio and an enrolled paper-trading session **shell** and SHALL place no opening orders and trigger no inline rebalance, so the new session starts **empty**, holding 100% cash equal to its allocated capital. The session's **opening allocation** SHALL instead be produced by its **first scheduled daily rebalance**, run through the standard rebalance path. Between the build and that first scheduled run the session SHALL remain empty.

The first scheduled rebalance SHALL be identical to any later rebalance for the session — it SHALL reason off the session's free cash, its open positions, and its total available value (realised and unrealised gains included). The only difference is that a freshly built session has no open positions yet, so its current value equals its allocated capital and there are no sells to place; there SHALL be no special-casing of the first allocation. All rebalance behaviors SHALL therefore apply to the opening allocation, including the trend gate, the company-fundamentals block, the risk-guardrail clamp, the reserved cash buffer, the unexecutable-weight redeploy, and the submit-sells-before-buys ordering.

The scheduled-rebalance **readiness gate** — which defers a scheduled rebalance until a freshly built session's opening orders have settled — SHALL treat a session that has **never been allocated** (one that placed no opening orders, having no recorded opening/initial-rebalance orders to wait on) as **ready**, rather than deferring it as awaiting a build fill, so the session's opening allocation is produced on its first scheduled run. A session built under the previous inline flow that recorded opening/initial-rebalance orders SHALL continue to be deferred until those orders have settled, exactly as before this change.

A **daily-cadence** crypto-scope session's opening allocation MAY be produced on the weekend crypto rebalance cadence as well as the weekday scheduled runs, per the crypto rebalance requirements; a **weekly- or monthly-cadence** session is not tended on the weekend cadence, so its opening allocation is produced on its first due weekday scheduled run. When the opening allocation cannot execute at the scheduled run (for example an all-equity session whose first scheduled run falls while the equities market is closed), it SHALL record a skipped run and place no orders, and the allocation SHALL be produced at the next scheduled opportunity.

#### Scenario: Build creates an enrolled empty session

- **WHEN** a build finishes creating the portfolio and session shell
- **THEN** the session SHALL hold 100% cash (its allocated capital) with no open positions, be enrolled in daily rebalancing, and have placed no opening orders and triggered no inline rebalance

#### Scenario: First scheduled rebalance produces the opening allocation

- **WHEN** the first scheduled daily rebalance runs for a freshly built, never-allocated session while its market is open
- **THEN** it SHALL size the opening orders against the session's current value equal to its allocated capital, with no sells, exactly as a normal rebalance would for a session with no open positions, and SHALL record the opening trades and a run entry

#### Scenario: Never-allocated session is ready for its first scheduled run

- **WHEN** a scheduled rebalance job considers a freshly built session that has never been allocated (no recorded opening/initial rebalance)
- **THEN** the job SHALL treat the session as ready and allocate it, rather than deferring it as awaiting a build fill

#### Scenario: Opening allocation applies rebalance-only enhancements

- **WHEN** the first scheduled rebalance runs for a session that opted into a rebalance-only enhancement (for example company fundamentals or the trend strategy)
- **THEN** the opening allocation SHALL apply that enhancement, exactly as a later rebalance for the session would

#### Scenario: Crypto session allocated on the weekend cadence

- **WHEN** the first available scheduled run for a freshly built daily-cadence crypto-scope session falls on the weekend crypto cadence
- **THEN** that run SHALL produce the crypto sleeve's opening allocation

#### Scenario: Market-closed first run is deferred

- **WHEN** a freshly built all-equity session's first scheduled rebalance runs while the equities market is closed
- **THEN** it SHALL record a skipped run with no orders, and the opening allocation SHALL be produced at the next scheduled opportunity

#### Scenario: Legacy session gates on its recorded initial rebalance

- **WHEN** a scheduled rebalance job considers a session built under the previous inline flow that carries a recorded initial rebalance whose orders have not yet settled
- **THEN** the job SHALL defer the session until that initial rebalance's orders have settled, exactly as before this change

#### Scenario: Weekly or monthly session opening allocation runs on a weekday

- **WHEN** a freshly built weekly- or monthly-cadence session has never been allocated
- **THEN** its opening allocation SHALL be produced on its next due weekday scheduled run, not on the weekend crypto cadence

### Requirement: Record sessions, trades, runs, and closed positions

The system SHALL persist, per paper-trading session, the executed trades (ticker, side, quantity, price, notional, signal type, order identity and status), a run entry per execution (counts and a trigger and status), the session's open positions in a ledger (per held ticker: quantity, weighted-average cost, and opened date), and closed positions with realized profit and loss when positions are exited. Every executed fill SHALL update the open-position ledger (a buy opens or increases an entry and re-computes its weighted-average cost; a sell reduces or removes it), and realized profit and loss SHALL be derived from the ledger entry's average cost and opened date. Each AI build or rebalance SHALL be recorded as an AI-portfolio event capturing the AI's output (its reasoning), the actions taken, and **the identifier of the AI model that produced the run**, and SHALL also persist the run's research transcript: the web searches performed during the run and, for each, the query and the results the agent received (or a note when a search was not performed, e.g. the per-run search budget was exhausted). Each trade, each closed position, and each run produced by an AI build or rebalance SHALL record a reference to the AI-portfolio event that produced it; trades, closed positions, and runs not produced by an AI build or rebalance — such as automatic stop-loss runs or scheduled/manual scanner runs — SHALL leave this reference empty.

#### Scenario: Trades and run recorded on execution

- **WHEN** a build or rebalance places orders
- **THEN** the system SHALL record a trade per executed order, a run entry summarizing the execution, updated open-position ledger entries, and (for exits) closed positions with realized P&L

#### Scenario: Trades and closed positions reference their run

- **WHEN** an AI build or rebalance records a trade or a closed position
- **THEN** the recorded trade or closed position SHALL reference the AI-portfolio event that produced it

#### Scenario: Runs reference their producing AI event

- **WHEN** an AI build or rebalance records a run entry
- **THEN** the recorded run SHALL reference the AI-portfolio event that produced it

#### Scenario: AI run records its model

- **WHEN** an AI build or rebalance records an AI-portfolio event
- **THEN** the recorded event SHALL capture the identifier of the model that produced the run

#### Scenario: Non-AI runs leave the event reference empty

- **WHEN** a run is recorded that was not produced by an AI build or rebalance — for example an automatic stop-loss run or a scheduled/manual scanner run
- **THEN** the recorded run SHALL leave the AI-portfolio event reference empty

#### Scenario: Research transcript persisted

- **WHEN** an AI build or rebalance reaches the agent and the agent performs web searches
- **THEN** the recorded AI-portfolio event SHALL persist each search's query and the results the agent received

#### Scenario: Research captured despite a mid-run failure

- **WHEN** an AI run fails after the agent has already performed one or more web searches
- **THEN** the recorded (failed) AI-portfolio event SHALL still persist the research captured before the failure

### Requirement: Rebalancing prompt includes company fundamentals

The system SHALL provide a **company-fundamentals** rebalance strategy as a
per-session **opt-in that defaults to off**, delivered as a new rebalance prompt
version (per the versioned-prompt requirement). When a session has opted into
fundamentals **and** is frozen on a prompt version at or after the
fundamentals-aware version, its rebalances SHALL supply the agent with a
per-ticker **company fundamentals** block attached to **both** the supplied buy
candidates and the current holdings, so the agent can weigh company financials
when deciding what to buy and when deciding whether to sell, trim, or hold. A
session that did not opt in, or that is frozen on a prompt version predating the
fundamentals-aware version, SHALL receive no fundamentals block and SHALL behave
exactly as it did before this change. The fundamentals-aware prompt version's
instructions SHALL describe the fundamentals object **defensively** — weighing it
when present and tolerating its absence — so that an opted-out session frozen on
that version reads correctly with no fundamentals attached.

For each asset that has usable fundamentals, the block SHALL carry only figures
derived from the asset's most recent stored annual financials, requiring no
additional data fetch at run time: **gross margin**, **operating margin**, and
**net margin** (each as a ratio of the corresponding income figure to revenue),
**diluted earnings per share** (falling back to basic EPS when diluted is absent),
and the absolute **revenue**, **net income**, and **operating cash flow** as scale
and profitability signals. The block SHALL NOT include price-derived ratios (such
as price-to-earnings), multi-period growth rates, or leverage / balance-sheet
metrics, because the stored data does not support them. A margin that cannot be
computed (for example, because revenue is zero or missing) SHALL be omitted rather
than reported as a misleading value.

When an asset has no usable fundamentals — a crypto asset, an asset with no stored
fundamentals record, or a record whose fetch did not produce usable data — the
block SHALL render an explicit **"fundamentals unavailable"** marker for that asset
rather than inventing figures or omitting the asset.

The prompt SHALL retain the existing rebalance constraints (long-only, target
weights sum to approximately 1.0, per-trade transaction-cost discipline, crypto
handled with around-the-clock tickers, discovery and web-search caps) and SHALL NOT
change the AI output schema — omitting a holding or giving it an allocation of ~0
still means sell/exit.

#### Scenario: Opted-in session on the fundamentals-aware prompt attaches the block

- **WHEN** a rebalance runs for a session that opted into fundamentals and is frozen on the fundamentals-aware prompt version (or later)
- **THEN** the agent SHALL be presented with a per-ticker fundamentals block on both the candidates and the current holdings

#### Scenario: Opted-out session receives no fundamentals block

- **WHEN** a rebalance runs for a session that did not opt into fundamentals, even if it is frozen on the fundamentals-aware prompt version
- **THEN** the agent SHALL be given the candidates and holdings without any fundamentals block

#### Scenario: Older sessions receive no fundamentals block

- **WHEN** a rebalance runs for a session frozen to a prompt version that predates the fundamentals-aware version
- **THEN** the agent SHALL be given the candidates and holdings without any fundamentals block, unchanged from that frozen version's behavior

#### Scenario: Fundamentals figures are derived from stored financials

- **WHEN** the fundamentals block is assembled for an asset whose stored financials include revenue and the corresponding income figures
- **THEN** that asset's fundamentals block SHALL report gross, operating, and net margins, diluted (or basic) EPS, and the absolute revenue, net income, and operating cash flow
- **AND** a margin whose revenue is zero or missing SHALL be omitted rather than reported as a misleading value

#### Scenario: Unavailable fundamentals are marked, not fabricated

- **WHEN** the fundamentals block is assembled for an asset that is crypto, has no stored fundamentals record, or has a record whose fetch produced no usable data
- **THEN** that asset SHALL be shown with a "fundamentals unavailable" marker and no invented figures

#### Scenario: Fundamentals-aware prompt preserves the output contract

- **WHEN** the fundamentals-aware rebalance prompt is used for a run
- **THEN** the agent SHALL still return long-only target allocations summing to approximately 1.0, with an omitted or ~0-weight holding meaning exit, unchanged from the prior prompt version's output schema

### Requirement: Rebalancing prompt includes the price-ML signal

The system SHALL provide a **price-ML** rebalance strategy as a per-session **opt-in that
defaults to off**, delivered as a new rebalance prompt version (per the versioned-prompt
requirement). When a session has opted into price ML **and** is frozen on a prompt version
at or after the price-ML-aware version, its rebalances SHALL supply the agent with a
per-ticker **price-ML advisory block** attached to **both** the supplied buy candidates
and the current holdings, so the agent can weigh the learned direction estimate when
deciding what to buy and when deciding whether to sell, trim, or hold. A session that did
not opt in, or that is frozen on a prompt version predating the price-ML-aware version,
SHALL receive no price-ML block and SHALL behave exactly as it did before this change. The
price-ML-aware prompt version's instructions SHALL describe the signal object
**defensively** — weighing it when present and tolerating its absence — so that an
opted-out session frozen on that version reads correctly with no signal attached.

The price-ML block for an asset SHALL carry only an **advisory direction signal** derived
from the stored model prediction: the predicted direction of the forward return over the
model's horizon (up or down), the prediction probability, the model's recent out-of-sample
accuracy, and the as-of date of the prediction. The signal SHALL be advisory input, not a
guaranteed forecast or a target weight, and the prompt instructions SHALL present the
recent out-of-sample accuracy so the agent can discount a weak signal. The prompt
instructions SHALL frame the signal as **long-only** guidance — an up signal reinforcing a
buy or hold, a down signal arguing to avoid or trim, **never** to open a short.

When an asset has no usable price-ML signal — no stored signal, a stale signal, or the
price-ML source is unavailable at run time — the block SHALL render an explicit **"ML
signal unavailable"** marker for that asset rather than inventing a direction or omitting
the asset. Signal unavailability SHALL NOT fail the rebalance.

The prompt SHALL retain the existing rebalance constraints (long-only, target weights sum
to approximately 1.0, per-trade transaction-cost discipline, crypto handled with
around-the-clock tickers, discovery and web-search caps) and SHALL NOT change the AI output
schema — omitting a holding or giving it an allocation of ~0 still means sell/exit.

#### Scenario: Opted-in session on the price-ML-aware prompt attaches the block

- **WHEN** a rebalance runs for a session that opted into price ML and is frozen on the
  price-ML-aware prompt version (or later)
- **THEN** the agent SHALL be presented with a per-ticker price-ML block on both the
  candidates and the current holdings

#### Scenario: Opted-out session receives no price-ML block

- **WHEN** a rebalance runs for a session that did not opt into price ML, even if it is
  frozen on the price-ML-aware prompt version
- **THEN** the agent SHALL be given the candidates and holdings without any price-ML block

#### Scenario: Older sessions receive no price-ML block

- **WHEN** a rebalance runs for a session frozen to a prompt version that predates the
  price-ML-aware version
- **THEN** the agent SHALL be given the candidates and holdings without any price-ML block,
  unchanged from that frozen version's behavior

#### Scenario: Unavailable signal is marked, not fabricated

- **WHEN** the price-ML block is assembled for an asset that has no stored signal, whose
  signal is stale, or when the price-ML source is unavailable
- **THEN** that asset SHALL be shown with an "ML signal unavailable" marker and no invented
  direction, and the rebalance SHALL proceed

#### Scenario: Price-ML-aware prompt preserves the output contract

- **WHEN** the price-ML-aware rebalance prompt is used for a run
- **THEN** the agent SHALL still return long-only target allocations summing to
  approximately 1.0, with an omitted or ~0-weight holding meaning exit, unchanged from the
  prior prompt version's output schema

### Requirement: Rebalancing prompt includes news sentiment

The system SHALL provide a **news-sentiment** rebalance strategy as a per-session
**opt-in that defaults to off**, delivered as a new rebalance prompt version (per the
versioned-prompt requirement). When a session has opted into news sentiment **and**
is frozen on a prompt version at or after the sentiment-aware version, its rebalances
SHALL supply the agent with a per-ticker **news-sentiment advisory block** attached to
**both** the supplied buy candidates and the current holdings, so the agent can weigh
recent news tone when deciding what to buy and when deciding whether to sell, trim, or
hold. A session that did not opt in, or that is frozen on a prompt version predating
the sentiment-aware version, SHALL receive no sentiment block and SHALL behave exactly
as it did before this change. The sentiment-aware prompt version's instructions SHALL
describe the sentiment object **defensively** — weighing it when present and tolerating
its absence — so that an opted-out session frozen on that version reads correctly with
no sentiment attached.

The sentiment block for an asset SHALL carry only an **advisory tone signal** derived
from recent news over a trailing window: an aggregate tone leaning positive, neutral,
or negative, together with the number of articles it was derived from. The signal
SHALL be advisory tone, not a return forecast or a target weight. The prompt
instructions SHALL frame the signal as **long-only** guidance — positive tone
reinforcing a buy or hold, negative tone arguing to avoid or trim, **never** to open
a short.

When an asset has no usable sentiment — no recent news in the window, or the sentiment
source is unconfigured or unavailable at run time — the block SHALL render an explicit
**"sentiment unavailable"** marker for that asset rather than inventing a tone or
omitting the asset. Sentiment unavailability SHALL NOT fail the rebalance.

The prompt SHALL retain the existing rebalance constraints (long-only, target weights
sum to approximately 1.0, per-trade transaction-cost discipline, crypto handled with
around-the-clock tickers, discovery and web-search caps) and SHALL NOT change the AI
output schema — omitting a holding or giving it an allocation of ~0 still means
sell/exit.

#### Scenario: Opted-in session on the sentiment-aware prompt attaches the block

- **WHEN** a rebalance runs for a session that opted into news sentiment and is frozen
  on the sentiment-aware prompt version (or later)
- **THEN** the agent SHALL be presented with a per-ticker news-sentiment block on both
  the candidates and the current holdings

#### Scenario: Opted-out session receives no sentiment block

- **WHEN** a rebalance runs for a session that did not opt into news sentiment, even if
  it is frozen on the sentiment-aware prompt version
- **THEN** the agent SHALL be given the candidates and holdings without any sentiment
  block

#### Scenario: Older sessions receive no sentiment block

- **WHEN** a rebalance runs for a session frozen to a prompt version that predates the
  sentiment-aware version
- **THEN** the agent SHALL be given the candidates and holdings without any sentiment
  block, unchanged from that frozen version's behavior

#### Scenario: Unavailable sentiment is marked, not fabricated

- **WHEN** the sentiment block is assembled for an asset that has no recent news, or
  when the sentiment source is unconfigured or unavailable
- **THEN** that asset SHALL be shown with a "sentiment unavailable" marker and no
  invented tone, and the rebalance SHALL proceed

#### Scenario: Sentiment-aware prompt preserves the output contract

- **WHEN** the sentiment-aware rebalance prompt is used for a run
- **THEN** the agent SHALL still return long-only target allocations summing to
  approximately 1.0, with an omitted or ~0-weight holding meaning exit, unchanged from
  the prior prompt version's output schema

### Requirement: Read paper-trading session data

The system SHALL let a client list paper-trading sessions and read a session's trades, runs, positions, its AI-portfolio events, and its daily portfolio-value snapshots. A session returned to a client SHALL include the name of the portfolio it trades so the client can identify the session by portfolio; when the portfolio cannot be resolved the name SHALL be absent (null) rather than causing an error. A session returned to a client SHALL include the benchmark it is compared against. A session returned to a client SHALL include the identifier of the AI model it runs on. A session returned to a client SHALL include its asset scope — whether it trades stocks only, crypto only, or both. A session returned to a client SHALL include its stop-loss configuration: whether the automatic stop-loss is enabled and, when enabled, its threshold percentage. A session returned to a client SHALL include its company-fundamentals configuration: whether company fundamentals are enabled. A session returned to a client SHALL include its price-ML configuration: whether the price-ML signal is enabled. A session returned to a client SHALL include its news-sentiment configuration: whether news sentiment is enabled. A session returned to a client SHALL include its watchlist-inclusion configuration: whether its candidate universe includes watchlist-membership assets. A session returned to a client SHALL include its risk-guardrail configuration: whether the risk guardrails are enabled and, when enabled, the maximum percentage per asset, the maximum percentage per asset class, the minimum number of positions, and the maximum invested percentage. A session returned to a client SHALL include its contributed capital (the sum of its recorded capital contributions, equal to its allocated capital). A session returned to a client SHALL additionally include its **live current value**, its **realised profit/loss**, and its **unrealised profit/loss**, computed by marking the session's open positions to market at read time: the live current value SHALL be the session's net asset value (cash plus open positions valued at current market quotes, net of cumulative transaction fees); the realised profit/loss SHALL be the session's cumulative closed-lot realised profit/loss (gross of fees); and the unrealised profit/loss SHALL be the current mark-to-market gain or loss on the session's open positions. These three figures SHALL be present both when listing sessions and when reading a single session, computed from current quotes at request time rather than returned from a stale stored valuation. An AI-portfolio event returned to a client SHALL include the AI's reasoning output and its persisted research transcript. A trade, closed position, or run returned to a client SHALL include the reference to the AI-portfolio event that produced it, when present. A session's value history SHALL be returned ordered oldest snapshot first, and each snapshot in the returned history SHALL carry the value of a buy-and-hold of the benchmark that receives the session's capital contributions on their effective dates — each contribution buying benchmark units at that date's benchmark price — so the benchmark line starts at the session's first contribution on the first snapshot date and steps up by each later contribution; for a session with a single contribution this is equivalent to a buy-and-hold of the allocated capital rebased to the first snapshot date. When the benchmark has no stored price on or before a snapshot's date, that snapshot's benchmark value SHALL be absent (null) rather than causing an error.

Each of a session's tabular list reads — its trades, runs, closed positions, and AI-portfolio events — SHALL support paging via a caller-supplied page size (limit) and a zero-based offset, returning at most the page size of rows starting at the offset within the read's existing ordering, together with the total number of rows recorded for that session and list. The AI-portfolio event read SHALL return its rows wrapped together with that total, in the same shape as the trades, runs, and closed-position reads (rather than a bare list without a total). Reads that source data for computed metrics rather than for a table — such as the closed-position profit-and-loss series behind the session KPIs — SHALL remain unpaged.

#### Scenario: Inspect a session

- **WHEN** a client requests a session's trades, runs, positions, or events
- **THEN** the system SHALL return the recorded data for that session

#### Scenario: Session identifies its portfolio

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include the name of the portfolio it trades

#### Scenario: Session reports its benchmark

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include the benchmark it is compared against

#### Scenario: Session reports its model

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include the identifier of the AI model it runs on

#### Scenario: Session reports its asset scope

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include its asset scope (stocks, crypto, or both), defaulting to both when no explicit scope was recorded

#### Scenario: Session reports its stop-loss configuration

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include whether its automatic stop-loss is enabled and, when enabled, its threshold percentage

#### Scenario: Session reports its fundamentals configuration

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include whether its company fundamentals are enabled, defaulting to disabled when no explicit setting was recorded

#### Scenario: Session reports its price-ML configuration

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include whether its price-ML signal is enabled, defaulting to disabled when no explicit setting was recorded

#### Scenario: Session reports its news-sentiment configuration

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include whether its news sentiment is enabled, defaulting to disabled when no explicit setting was recorded

#### Scenario: Session reports its watchlist-inclusion configuration

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include whether its candidate universe includes watchlist-membership assets, defaulting to disabled when no explicit setting was recorded

#### Scenario: Session reports its guardrail configuration

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include whether its risk guardrails are enabled and, when enabled, the maximum percentage per asset, the maximum percentage per asset class, the minimum number of positions, and the maximum invested percentage

#### Scenario: Session reports its contributed capital

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include its contributed capital, equal to the sum of its recorded capital contributions (its allocated capital)

#### Scenario: Session reports its live value and profit/loss

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include its live current value (net asset value marked to current quotes, net of fees), its cumulative realised profit/loss, and its current unrealised profit/loss on open positions, computed from current quotes at request time rather than from a stale stored valuation

#### Scenario: Listed sessions are marked to market

- **WHEN** a client lists sessions while a session holds open positions whose quotes have moved since the last stored snapshot
- **THEN** that session's returned current value and unrealised profit/loss SHALL reflect the current quotes at request time, not the last stored snapshot

#### Scenario: Event includes reasoning and research

- **WHEN** a client reads an AI-portfolio event
- **THEN** the returned event SHALL include the AI reasoning output and the persisted research transcript

#### Scenario: Run reports its producing AI event

- **WHEN** a client reads a session's runs
- **THEN** each returned run SHALL include the reference to the AI-portfolio event that produced it when present, and SHALL omit it (null) for runs not produced by an AI build or rebalance

#### Scenario: Read a page of a session's list

- **WHEN** a client requests a session's trades, runs, closed positions, or AI-portfolio events with a page size and an offset
- **THEN** the system SHALL return at most that many rows starting at the given offset within the read's existing ordering, together with the total number of rows recorded for that session and list

#### Scenario: Event read reports its total

- **WHEN** a client reads a session's AI-portfolio events
- **THEN** the response SHALL contain the requested page of events wrapped together with the total number of events recorded for that session

#### Scenario: Offset beyond the end returns an empty page with the true total

- **WHEN** a client requests a page whose offset is at or beyond the number of recorded rows for one of these lists
- **THEN** the system SHALL return an empty page of rows together with the true total for that session and list

#### Scenario: Read session value history

- **WHEN** a client requests a session's value history
- **THEN** the system SHALL return the session's daily value snapshots ordered oldest first, each with its date, total value, cash value, positions value, day's profit and loss, and the contribution-aware rebased benchmark value as of that date

#### Scenario: Benchmark line reflects a later capital contribution

- **WHEN** a client requests the value history of a session that received a capital contribution after it started
- **THEN** each snapshot's benchmark value on or after the contribution's effective date SHALL include benchmark units bought with the contributed amount at that date's benchmark price, so the benchmark line steps up by the contribution rather than ignoring it

#### Scenario: Benchmark price missing for a date

- **WHEN** a client requests a session's value history and the benchmark has no stored price on or before a snapshot's date
- **THEN** the system SHALL return that snapshot with the benchmark value absent rather than failing the request

### Requirement: Benchmark index catalog

The system SHALL offer a fixed catalog of selectable market benchmark indexes to compare a session with. The catalog SHALL comprise: S&P 500, Dow Jones Industrial Average, NYSE Composite, Nasdaq Composite, Nasdaq-100, Russell 2000, S&P 100, S&P MidCap 400, and Wilshire 5000. Each catalog entry SHALL have a stable identifier used to reference it from a session, a human-readable display name, and a market-data symbol the system uses to fetch its prices. A client SHALL be able to read the catalog so it can present the available benchmarks for selection. A session SHALL reference a benchmark only by a catalog identifier; a value outside the catalog SHALL be rejected.

#### Scenario: Read the benchmark catalog

- **WHEN** a client requests the benchmark catalog
- **THEN** the system SHALL return the fixed set of benchmark indexes, each with its identifier and display name

#### Scenario: Only catalog benchmarks are accepted

- **WHEN** a request selects a benchmark identifier that is not in the catalog
- **THEN** the system SHALL reject the request rather than accept an unknown benchmark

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

### Requirement: Scheduled ingestion of benchmark index prices

The system SHALL, on a scheduled trigger, fetch and store the daily closing price of every benchmark index in the catalog into a benchmark price series keyed by benchmark identifier and date. The trigger SHALL be a cron-guarded endpoint protected by the shared cron-token secret, and SHALL reject a request with a missing or invalid token. Ingestion SHALL be idempotent per benchmark per date: re-running the trigger SHALL update the stored close for a date rather than create a duplicate. Ingestion SHALL store enough history for each benchmark that a session started in the past can be compared from its start date. A benchmark whose price data cannot be fetched SHALL be skipped without failing the ingestion of the other benchmarks.

#### Scenario: Daily ingestion stores index closes

- **WHEN** the benchmark-ingestion trigger runs with a valid cron token
- **THEN** the system SHALL fetch and store the daily closing prices for every catalog benchmark

#### Scenario: Ingestion is idempotent per benchmark and date

- **WHEN** the ingestion trigger runs more than once covering the same date for a benchmark
- **THEN** the system SHALL retain a single stored close per benchmark per date, reflecting the latest fetch, rather than creating duplicates

#### Scenario: One benchmark's failure does not abort ingestion

- **WHEN** one benchmark's price data cannot be fetched during ingestion
- **THEN** the system SHALL skip that benchmark and still ingest the others

#### Scenario: Invalid cron token is rejected

- **WHEN** the ingestion trigger is called without a valid cron token
- **THEN** the system SHALL reject the request and store no prices

### Requirement: Change a session's benchmark

The system SHALL let a client change the benchmark index a paper-trading session is compared against at any time, to any identifier in the benchmark catalog. Changing the benchmark SHALL affect subsequent comparisons for that session (its value-history benchmark values, KPI benchmark and excess return, and its line in the daily report) and SHALL NOT alter the session's recorded trades, positions, or value snapshots. A request to change the benchmark of an unknown session SHALL fail as not found, and a request naming a benchmark outside the catalog SHALL be rejected.

#### Scenario: Change the benchmark

- **WHEN** a client changes an existing session's benchmark to another catalog benchmark
- **THEN** the system SHALL persist the new benchmark for the session and subsequent comparisons SHALL use it

#### Scenario: Unknown session

- **WHEN** a client changes the benchmark of a session id that does not exist
- **THEN** the system SHALL respond with a not-found error

#### Scenario: Benchmark outside the catalog

- **WHEN** a client changes a session's benchmark to an identifier not in the catalog
- **THEN** the system SHALL reject the request and leave the session's benchmark unchanged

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

### Requirement: Trade both equities and crypto assets

The system SHALL determine each asset's class (equity or crypto) from its stored
asset record and route brokerage calls accordingly. For crypto it SHALL translate
symbols between the universe's canonical format (e.g. `BTC-USD`) and the brokerage
format (e.g. `BTC/USD`) at the brokerage boundary, submit orders with a
crypto-compatible time-in-force and fractional quantities, and read quotes from the
brokerage's crypto market-data endpoints. Positions returned by the brokerage SHALL
be reconciled back to canonical universe tickers. Equity routing SHALL be unchanged.

#### Scenario: Crypto order routing

- **WHEN** the executor places an order for an asset classified as crypto
- **THEN** the system SHALL send the brokerage-format crypto symbol with a
  crypto-compatible time-in-force and a fractional quantity, not an equities-style
  whole-share day order

#### Scenario: Crypto quote routing

- **WHEN** the executor requests a quote for a crypto asset
- **THEN** the system SHALL obtain the price from the brokerage's crypto market-data
  endpoint rather than the equities endpoint

#### Scenario: Position reconciliation

- **WHEN** the brokerage reports a crypto position in its own symbol format
- **THEN** the system SHALL map it to the canonical universe ticker so it matches
  the portfolio's holdings during rebalance

### Requirement: Fractional sizing for crypto

The system SHALL size crypto positions as fractional units of the asset, skipping a
position only when its value falls below the brokerage's minimum tradable notional.
Equity sizing is governed by the "Fractional sizing for fractionable equities"
requirement.

#### Scenario: Fractional crypto position

- **WHEN** a crypto allocation buys less than one whole unit at the current price
- **THEN** the system SHALL place a fractional-unit order rather than skipping it

#### Scenario: Below minimum notional

- **WHEN** a crypto allocation's value is below the brokerage minimum notional
- **THEN** the system SHALL skip that position without failing the run and record it
  as not executed

### Requirement: Fractional sizing for fractionable equities

The system SHALL size an equity position in fractional shares when the asset is known
to be fractionable at the brokerage, so the position reaches its target weight without
leaving the sub-one-share remainder as idle cash. When the asset is not known to be
fractionable — including when its fractionability is unknown — the system SHALL size it
in whole shares as before. Fractional share quantities SHALL be rounded to a fixed
quantity precision. The system SHALL skip an equity allocation only when its value falls
below a configured minimum tradable notional (rather than skipping any allocation worth
less than one whole share), recording the skipped allocation as not executed without
failing the run. This applies uniformly at build, at rebalance (where the traded amount
is the signed difference between the target and current position), and at position exit.

When the system places a fractional equity order, that order SHALL use an order type and
time-in-force the brokerage accepts for fractional equity trading (a market or day-limit
order with a day time-in-force). Whole-share equity orders SHALL be unaffected.

An asset's equity fractionability SHALL be determined from the brokerage at the time the
asset is added to the universe and persisted on the asset record; assets added before
this capability existed SHALL have their fractionability backfilled from the brokerage,
and any asset whose fractionability cannot be determined SHALL be treated as
non-fractionable.

#### Scenario: Fractionable equity sized to target weight

- **WHEN** an equity allocation for a fractionable asset does not divide evenly into
  whole shares at the current price
- **THEN** the system SHALL place a fractional-share order sized to the target weight
  rather than truncating down to whole shares

#### Scenario: Non-fractionable equity stays whole-share

- **WHEN** an equity allocation is for an asset that is not fractionable (or whose
  fractionability is unknown)
- **THEN** the system SHALL size the position in whole shares, as it did before this
  capability

#### Scenario: Equity allocation below minimum notional

- **WHEN** an equity allocation's value is below the configured minimum tradable
  notional
- **THEN** the system SHALL skip that position without failing the run and record it as
  not executed, rather than skipping it on a one-share threshold

#### Scenario: Fractional equity rebalance trades the delta

- **WHEN** a rebalance changes a fractionable equity's target weight so the target
  share quantity differs from the current holding by a fractional amount above the dust
  threshold
- **THEN** the system SHALL trade the fractional difference toward the target rather
  than requiring at least a one-share change

#### Scenario: Fractional equity order uses a compatible order type

- **WHEN** the system submits a fractional equity order to the brokerage
- **THEN** the order SHALL use a market or day-limit order with a day time-in-force so
  the brokerage accepts the fractional quantity

#### Scenario: Fractionability determined at add time and backfilled

- **WHEN** an asset is added to the universe, or an asset predating this capability is
  encountered
- **THEN** the system SHALL record whether the brokerage lists the asset as fractionable
  (treating an undeterminable result as non-fractionable) and use that flag when sizing
  equity orders

### Requirement: Rebalance crypto around the clock

Because crypto trades 24/7, the daily rebalance SHALL execute crypto trades even
when the equities market is closed. When the equities market is closed, the system
SHALL still rebalance crypto holdings and targets and SHALL skip only the equity
orders. The system SHALL record the run as skipped (no orders) only when nothing is
tradable — that is, the equities market is closed and neither the current positions
nor the targets include any crypto.

#### Scenario: Crypto rebalances while equities market is closed

- **WHEN** a daily rebalance runs while the equities market is closed and the
  session holds or targets crypto
- **THEN** the system SHALL trade the crypto toward its targets and skip equity
  orders, recording the run as executed rather than skipped

#### Scenario: Nothing tradable while closed

- **WHEN** a daily rebalance runs while the equities market is closed and neither
  the positions nor the targets include any crypto
- **THEN** the system SHALL record a skipped run and mark the rebalance event
  skipped

### Requirement: Weekend crypto rebalance selects sessions by configured crypto scope

The scheduled crypto-only (weekend) rebalance SHALL select the sessions it rebalances by each session's **configured** asset scope rather than its current holdings. It SHALL rebalance only active daily-rebalancing AI-managed sessions whose configured asset scope includes crypto (scope is crypto or both). A session configured stocks-only SHALL be excluded from the crypto-only rebalance and reported as skipped for not being crypto-scoped, even if it currently holds or targets a crypto asset. A session with no persisted scope (for example one built before an explicit scope existed) SHALL be treated as the default scope (both) and is therefore included.

#### Scenario: Stocks-only session excluded even when holding crypto

- **WHEN** the crypto-only rebalance runs and an active daily-rebalancing session is configured stocks-only but currently holds or targets a crypto asset
- **THEN** the system SHALL exclude that session from the crypto-only rebalance, report it as skipped for not being crypto-scoped, and SHALL NOT place any crypto order for it

#### Scenario: Crypto and both scopes are rebalanced

- **WHEN** the crypto-only rebalance runs and an active daily-rebalancing session's configured scope is crypto or both
- **THEN** the system SHALL include that session in the crypto-only rebalance

### Requirement: Skip a rebalance run that can only buy with no deployable cash

During any rebalance (full or crypto-only), after the run has planned its sell and buy intents and **before it submits any order**, the system SHALL skip the run when the plan contains **no sell intents** AND the session has **no deployable unallocated cash** to fund the planned buys. Deployable unallocated cash SHALL be the session's free cash in excess of the reserved cash buffer — the cash available to fund new buys once the buffer is set aside — and is "none" when it is insufficient to fund any planned buy. When the run is skipped this way the system SHALL submit no orders, record the run as a skipped/no-op run, and send the informational skip notification described in "Notify when a selected session's rebalance is skipped" rather than the trade-success notification. A run whose plan includes at least one sell SHALL proceed (it reallocates), and a buy-only run that has deployable unallocated cash SHALL proceed (it deploys the cash). As a consequence, the first rebalance immediately after a build — when the allocated capital is already deployed and only the reserved cash buffer remains — SHALL be skipped.

#### Scenario: Buy-only plan with no deployable cash is skipped

- **WHEN** a rebalance plans only buy intents (no sells) and the session has no unallocated cash beyond the reserved cash buffer to fund them
- **THEN** the system SHALL submit no orders, record the run as skipped, and send the informational skip notification rather than a trade-success notification

#### Scenario: First rebalance right after a build is skipped

- **WHEN** the first rebalance after a build runs, with the allocated capital already deployed into positions and only the reserved cash buffer remaining
- **THEN** the planned run SHALL be buy-only with no deployable cash and the system SHALL skip it, submitting no orders and sending the informational skip notification

#### Scenario: Buy-only plan with deployable cash still runs

- **WHEN** a rebalance plans only buy intents (no sells) and the session holds unallocated cash beyond the reserved buffer
- **THEN** the system SHALL proceed with the run and deploy the cash into the planned buys

#### Scenario: Plan with a sell still runs

- **WHEN** a rebalance plans at least one sell intent
- **THEN** the system SHALL proceed with the run regardless of deployable cash

### Requirement: Notify when a selected session's rebalance is skipped

When a session's scheduled rebalance is actually engaged (the session was selected for the run) but the run is then skipped as a no-op, the system SHALL send one informational Pushover notification for that session naming the session's portfolio and the reason it was skipped, so the user is informed that the scheduled rebalance did nothing and why. This SHALL cover both the pre-agent crypto-only skip (no crypto to act on and no deployable cash to buy crypto) and the post-plan buy-only skip (no sells and no deployable cash, including the first rebalance after a build), on weekdays and weekends alike. This notification is informational and is distinct from the trade-success notification sent when a rebalance executes orders.

The system SHALL NOT send any notification for a session that was never engaged by the run — specifically a session excluded from the weekend crypto rebalance for not being crypto-scoped, and a stocks-only session skipped on a weekend end-of-day snapshot. Informing happens only when there was processing to report.

#### Scenario: Skipped crypto-only run informs the user

- **WHEN** a crypto-only rebalance for a selected session is skipped because it holds no crypto and has no deployable cash to buy crypto
- **THEN** the system SHALL send one informational notification naming the session's portfolio and the skip reason

#### Scenario: Skipped buy-only run informs the user

- **WHEN** a rebalance for a selected session is skipped because its plan is buy-only with no deployable cash (including the first rebalance after a build)
- **THEN** the system SHALL send one informational notification naming the session's portfolio and the skip reason

#### Scenario: Excluded and snapshot-skipped sessions stay silent

- **WHEN** a session is excluded from the weekend crypto rebalance for not being crypto-scoped, or a stocks-only session is skipped on a weekend end-of-day snapshot
- **THEN** the system SHALL send no notification for that session

### Requirement: Browse AI run history and details

The system SHALL let a client list AI runs (build and rebalance events) across all sessions, ordered newest first, with pagination and optional filtering by run type and status, and SHALL return a total count for the applied filter. The system SHALL let a client open a single AI run by its identifier and receive that run's detail: the run's reasoning output and research transcript, the identifier of the AI model that produced the run, the trades it opened, and the positions it closed (the trades and closed positions referencing that run). Requesting an unknown run identifier SHALL return a not-found error.

#### Scenario: List runs across sessions

- **WHEN** a client requests the AI run list
- **THEN** the system SHALL return AI runs across all sessions ordered newest first, honoring pagination and any type/status filter, together with the matching total count

#### Scenario: Open a run's detail

- **WHEN** a client requests a run by its identifier
- **THEN** the system SHALL return the run's reasoning, its research transcript, the identifier of the model that produced it, the trades it opened, and the positions it closed

#### Scenario: Unknown run

- **WHEN** a client requests a run identifier that does not exist
- **THEN** the system SHALL return a not-found error

### Requirement: Maintain a per-session open-position ledger

The system SHALL maintain, per paper-trading session, a ledger of its currently open
positions — one entry per held ticker carrying the open quantity, a weighted-average
cost basis, and the date the position was opened. This ledger SHALL be the source of
truth for what a session holds and at what cost. The system SHALL NOT determine a
session's holdings by intersecting account-wide brokerage positions with the
portfolio's ticker list; the brokerage SHALL be used only to submit orders and to
price positions.

Every executed fill SHALL update the ledger: a buy SHALL open a new ledger entry or
increase an existing entry's quantity and re-compute its weighted-average cost from
the filled price; a sell SHALL reduce the entry's quantity and, when the position is
fully exited, remove the entry. A session's holdings SHALL be attributed to that
session alone, so two sessions holding the same ticker SHALL each track their own
quantity and cost basis independently.

Rebalance SHALL compute its share deltas from the ledger's current quantities, and
close SHALL liquidate the positions recorded in the ledger. Realized profit and loss
recorded when a position is exited SHALL use the ledger entry's average cost as the
entry price and its opened date as the entry date.

#### Scenario: Buy opens or increases a ledger entry

- **WHEN** a build or rebalance executes a buy fill for a session
- **THEN** the system SHALL create the session's ledger entry for that ticker, or
  increase its quantity and re-compute its weighted-average cost from the filled price

#### Scenario: Sell reduces or closes a ledger entry

- **WHEN** a rebalance or close executes a sell fill for a session
- **THEN** the system SHALL reduce that ledger entry's quantity and remove the entry
  when the position is fully exited

#### Scenario: Holdings are attributed per session

- **WHEN** two sessions each hold the same ticker
- **THEN** each session's ledger SHALL reflect only its own quantity and cost basis,
  independent of the other session and of the account-wide brokerage position

#### Scenario: Rebalance and close read the ledger

- **WHEN** a rebalance computes deltas or a close liquidates positions
- **THEN** the system SHALL use the session's ledger quantities as the current
  holdings, not the account-wide brokerage positions

#### Scenario: Realized P&L uses ledger basis

- **WHEN** a position is exited
- **THEN** the recorded realized profit and loss SHALL use the ledger entry's average
  cost as the entry price and its opened date as the entry date

### Requirement: Value equity positions at the last official close when the market is closed

The system SHALL value a session's open **equity** positions at the **last official
daily close** whenever the equity market is closed, rather than at a live intraday
quote, so that a session's valuation does not drift while the market it trades in is
closed. The last official close SHALL be the close of the **most recent completed
trading session** as of the valuation: after a trading day's close it is that same
day's close, and on a weekend or market holiday it is the prior trading day's close.
**Crypto** positions SHALL always be valued at their current live price, because
crypto trades around the clock.

A stored close that is **older** than the most recent completed trading session is
**stale** and SHALL NOT be used: valuing an equity from a stale close would report
the previous session's move a day late. A stale (or missing) stored close SHALL be
treated as "close unavailable" and the valuation SHALL fall back to a live quote
(immediately after the close a live quote reflects the official close), otherwise the
position's average cost, rather than failing the valuation. The staleness rule SHALL
never classify the prior trading day's close as stale on a non-trading day (for
example, Friday's close is fresh for a Saturday or Sunday valuation).

Whether the equity market is open SHALL be determined from the broker's market clock,
the same signal that governs weekend/holiday equity trading. When the equity market
is **open**, equity positions SHALL continue to be valued at current live quotes as
before.

This marking rule SHALL apply uniformly wherever this specification requires a
session's open positions to be "marked to market" or valued at "current market
quotes" — specifically the end-of-day value snapshot, the live session performance
KPI summary, the session's P&L and return reads, automated rebalance sizing against
the session's current marked-to-market value, and the consolidated daily-run learning
snapshot — so that every valuation path reports the same closed-market value.

Because equity positions are held flat at the last official close while the market is
closed, a session that holds only equities SHALL report no day-over-day value change
across a non-trading day (for example a weekend or a full market holiday), rather
than appearing to gain or lose from live-quote drift or from a lagged close arriving
late.

#### Scenario: Equities valued at the last official close while the market is closed

- **WHEN** a session's value is computed while the equity market is closed and the
  session holds equity positions
- **THEN** the system SHALL mark those equity positions to their last official daily
  close rather than a live intraday quote

#### Scenario: End-of-day valuation reflects the same day's close

- **WHEN** a session's value is computed after the close of a trading day and that
  day's official close is stored
- **THEN** the system SHALL mark the session's equity positions to **that day's**
  close, not the previous trading day's close

#### Scenario: Stale stored close falls back to a live quote

- **WHEN** a session's value is computed while the equity market is closed and an
  equity position's latest stored close is older than the most recent completed
  trading session
- **THEN** the system SHALL NOT use the stale close and SHALL fall back to a live
  quote if available, otherwise the position's average cost

#### Scenario: Prior trading day's close is fresh on a non-trading day

- **WHEN** a session's value is computed on a non-trading day (for example a
  Saturday) and the prior trading day's close is stored
- **THEN** the system SHALL treat that close as the last official close and use it,
  not classify it as stale

#### Scenario: Crypto still valued live while the equity market is closed

- **WHEN** a session's value is computed while the equity market is closed and the
  session holds crypto positions
- **THEN** the system SHALL value those crypto positions at their current live price,
  not at a stale close

#### Scenario: Equities valued live while the market is open

- **WHEN** a session's value is computed while the equity market is open
- **THEN** the system SHALL value its open equity positions at current live quotes,
  unchanged from prior behavior

#### Scenario: Stocks-only session is flat across a non-trading day

- **WHEN** a stocks-only session is valued on a non-trading day (for example a
  Saturday or a full market holiday) and again on the following trading-day marks
- **THEN** its equity value on the non-trading day SHALL equal the last official
  close, so it reports no day-over-day change attributable to live-quote drift or to
  a lagged close

#### Scenario: Close unavailable falls back without failing

- **WHEN** the equity market is closed and an equity position's last official close
  cannot be obtained
- **THEN** the system SHALL fall back to a live quote if available, otherwise the
  position's average cost, rather than failing the valuation

### Requirement: Snapshot session portfolio value at end of day

The system SHALL, on a scheduled end-of-day trigger, record one portfolio-value
snapshot per active AI-managed session **selected for the day** (a session whose
strategy is AI-managed and whose status is active) and send a daily
profit-and-loss report. On a **weekday** (Monday–Friday) the selected sessions SHALL
be all active AI-managed sessions. On a **weekend day** (Saturday or Sunday,
determined by calendar in the snapshot timezone, ignoring market holidays) the
selected sessions SHALL be only those that **currently hold at least one crypto
position**; an active AI-managed session that holds no crypto position SHALL be
skipped entirely on a weekend — neither a snapshot recorded nor a notification sent.
Weekend selection SHALL be determined from the session's actual open holdings, not
from its configured asset scope, so that a session configured to allow crypto but
currently holding none is skipped on a weekend just as a stocks-only session is. The
trigger SHALL be a cron-guarded endpoint protected by the shared cron-token secret,
and SHALL reject a request with a missing or invalid token. Recording SHALL be
idempotent per session per day: re-running the trigger on the same calendar day SHALL
update that day's snapshot rather than create a duplicate.

The end-of-day snapshot and its P&L report are intended to run on **every calendar
day, including weekends**, so that a session's value and profit and loss are recorded
and reported on days its holdings move — notably its crypto sleeve, which trades
around the clock and is rebalanced on weekends. On weekends the trigger SHALL record
and report only for sessions that **currently hold crypto**, since a session holding
no crypto does not move while the equity market is closed. The trigger SHALL operate
on any day it is validly called, with no dependence on the equity market being open;
the scheduling cadence itself is a deployment concern (the cron schedule), not
enforced by this endpoint.

Each snapshot SHALL record the session's total value, its cash value, the market
value of its held positions, the day's profit and loss (absolute and percent), and a
per-position breakdown (per held ticker: quantity, price, market value, unrealized
profit and loss, and return). A session's total value SHALL be computed by marking its
open positions — taken from the session's position ledger — to market (valuing equity
positions at the last official close when the equity market is closed, per "Value
equity positions at the last official close when the market is closed") and combining
them with the session's contributed capital and realized profit and loss. The day's
profit and loss SHALL be measured against the
session's most recent prior snapshot, or against its contributed capital at the start
when no prior snapshot exists, and SHALL exclude any capital contribution recorded for
that same day — a day on which capital is added SHALL NOT report that added cash as a
day's gain. A session holding no positions SHALL record an all-cash snapshot.

The report SHALL contain, for each session snapshotted, a line with the session's
total value and the day's profit and loss (absolute and percent), the session's
benchmark and the session's return versus that benchmark (the benchmark's return over
the session's period and the session's excess return), plus the session's single
best-performing and single worst-performing individual holding ranked by their
**daily price change** — the change in a holding's price since the session's most
recent earlier value snapshot (`current snapshot price ÷ previous snapshot price −
1`). Because this daily price change is a property of the asset's price move over the
day and not of any session's cost basis, the same ticker SHALL read identically in
every session's report on a given day. This best/worst figure is the **day's** price
move and SHALL NOT be the holding's since-entry return (price versus the session's
average cost). A holding SHALL be excluded from the best/worst ranking when the
session has no earlier snapshot to compare against, when the holding did not appear in
that earlier snapshot (for example a position first opened that day), or when its
earlier price is missing or not positive; when no held asset remains comparable the
best/worst line SHALL be omitted from that session's report. When a session's
benchmark comparison is
unavailable, its line SHALL still be reported without the benchmark figures. A failure
to deliver the report SHALL NOT fail the snapshot job.

#### Scenario: Daily snapshot recorded for active AI sessions

- **WHEN** the end-of-day snapshot trigger runs on a weekday with a valid cron token
- **THEN** the system SHALL record a value snapshot for each active AI-managed
  session and SHALL NOT record snapshots for paused, stopped, or non-AI sessions

#### Scenario: Snapshot and report run on weekends

- **WHEN** the end-of-day snapshot trigger runs on a weekend (a day the equity
  market is closed) and a session currently holds at least one crypto position
- **THEN** the system SHALL record a value snapshot for that session and send the
  daily P&L report, marking crypto to its live price and any equity holdings to their
  last official close, without requiring the equity market to be open

#### Scenario: Weekend skips stocks-only sessions entirely

- **WHEN** the end-of-day snapshot trigger runs on a weekend and a session holds no
  crypto position (for example a stocks-only session)
- **THEN** the system SHALL skip that session entirely — recording no snapshot and
  sending no notification for it

#### Scenario: Weekend skips a crypto-allowed session that holds no crypto

- **WHEN** the end-of-day snapshot trigger runs on a weekend and a session is
  configured to allow crypto (scope crypto or both, or no persisted scope) but
  currently holds no crypto position
- **THEN** the system SHALL skip that session entirely on that weekend, because
  weekend selection is determined by actual crypto holdings rather than configured
  scope

#### Scenario: Snapshot is idempotent per day

- **WHEN** the snapshot trigger runs twice on the same calendar day for a session
- **THEN** the system SHALL retain a single snapshot for that session and day,
  reflecting the latest run, rather than creating a duplicate

#### Scenario: Daily P&L baseline

- **WHEN** a snapshot is recorded for a session that has a prior snapshot
- **THEN** the day's profit and loss SHALL be the change in total value since the
  prior snapshot; **AND WHEN** the session has no prior snapshot, the day's profit
  and loss SHALL be measured against the session's contributed capital

#### Scenario: Capital contributed on a snapshot day is not counted as a gain

- **WHEN** a snapshot is recorded for a session on a day that session received a capital contribution
- **THEN** the day's profit and loss SHALL exclude the contributed amount, so adding capital does not appear as a day's gain

#### Scenario: Daily report summarizes P&L and extremes

- **WHEN** the snapshot job completes and a session is snapshotted with at least one
  held asset that has a comparable earlier-snapshot price
- **THEN** the system SHALL send that session's report line showing value, P&L, and
  the session's return versus its benchmark, and SHALL include that session's best-
  and worst-performing individual holding ranked by each holding's daily price change

#### Scenario: Best/worst holding reflects the day's price move, not cost basis

- **WHEN** two different sessions each hold the same ticker at a different average
  cost and both are snapshotted on the same day with that ticker having an
  earlier-snapshot price
- **THEN** that ticker's reported daily price change SHALL be identical in both
  sessions' reports (computed from the current versus previous snapshot price), and
  SHALL NOT differ by each session's cost basis

#### Scenario: First report for a session omits the best/worst line

- **WHEN** a session is snapshotted and has no earlier value snapshot to compare
  against (its first daily report)
- **THEN** the session's report line SHALL be sent without a best/worst holding line

#### Scenario: Holding without a comparable prior price is excluded

- **WHEN** a session is snapshotted and a held asset did not appear in the session's
  most recent earlier snapshot, or its earlier price is missing or not positive
- **THEN** that asset SHALL be excluded from the best/worst ranking while other
  holdings with a comparable earlier price are still ranked, and when no held asset
  remains comparable the best/worst line SHALL be omitted from that session's report

#### Scenario: Benchmark comparison unavailable in the report

- **WHEN** a snapshotted session's benchmark comparison cannot be computed
- **THEN** the session's report line SHALL still be included without the benchmark figures

#### Scenario: Report delivery failure does not fail the job

- **WHEN** report delivery fails
- **THEN** the snapshot job SHALL still complete and the recorded snapshots SHALL
  remain persisted

#### Scenario: Invalid cron token is rejected

- **WHEN** the snapshot trigger is called without a valid cron token
- **THEN** the system SHALL reject the request and record no snapshots

### Requirement: Archive a stopped paper-trading session

The system SHALL let a client archive a paper-trading session and later unarchive
it. Archiving SHALL be a reversible, non-destructive state: an archived session
retains all of its data (trades, runs, positions, events, value snapshots) and can
be restored. A session SHALL be considered archived when, and only when, it carries
an archive timestamp.

The system SHALL allow archiving only a session whose status is stopped; a request
to archive an active or paused session SHALL be rejected without changing the
session. Unarchiving SHALL clear the archive timestamp and SHALL be allowed for any
archived session regardless of its status. Archiving or unarchiving an unknown
session SHALL respond 404.

Archiving and unarchiving SHALL change only the session's archived state; they SHALL
NOT alter the session's status or delete any related data.

#### Scenario: Archive a stopped session

- **WHEN** a client archives a session whose status is stopped
- **THEN** the system SHALL mark the session archived and retain all of its trades,
  runs, positions, events, and value snapshots

#### Scenario: Reject archiving a non-stopped session

- **WHEN** a client attempts to archive a session whose status is active or paused
- **THEN** the system SHALL reject the request and SHALL leave the session
  unarchived

#### Scenario: Unarchive a session

- **WHEN** a client unarchives an archived session
- **THEN** the system SHALL clear its archived state and return it to the default
  session list, without changing its status

#### Scenario: Archive an unknown session

- **WHEN** a client archives or unarchives a session id that does not exist
- **THEN** the system SHALL respond 404

### Requirement: Archive-aware session listing

The system SHALL exclude archived sessions from the default session list, and SHALL
provide a way to include archived sessions on request. When archived sessions are
included, each session returned SHALL carry its archived state so a client can
distinguish archived from active rows. The archived filter SHALL compose with the
existing status filter.

#### Scenario: Default list hides archived sessions

- **WHEN** a client lists paper-trading sessions without asking for archived rows
- **THEN** the system SHALL return only sessions that are not archived

#### Scenario: Include archived sessions on request

- **WHEN** a client lists paper-trading sessions and opts to include archived rows
- **THEN** the system SHALL return both archived and non-archived sessions, each
  indicating its archived state

### Requirement: Reconcile a session's order status against the broker

The system SHALL reconcile a paper-trading session's recorded trades against the
broker until each trade reaches a terminal order status. For each of the session's
trades that carries a broker order id and whose recorded order status is not yet
terminal, the system SHALL query the broker for the current state of that order and
SHALL update the trade's recorded order status, filled price, and filled time to
match the broker's current values. Terminal order statuses (filled, cancelled,
rejected) SHALL NOT be re-queried, and a trade without a broker order id SHALL be
left unchanged.

If the broker cannot be reached or does not recognise an order, that trade SHALL be
left unchanged and reconciliation of the remaining trades SHALL continue; a
transient broker failure SHALL NOT corrupt or discard already-recorded trade data.

Reconciling an unknown session SHALL respond 404.

#### Scenario: A pending order fills

- **WHEN** a session is reconciled and one of its trades — recorded as non-terminal
  — is now reported by the broker as filled at a known price and time
- **THEN** the system SHALL update that trade's order status to filled and record
  the broker's fill price and fill time

#### Scenario: Terminal trades are not re-queried

- **WHEN** a session is reconciled and a trade is already in a terminal order status
- **THEN** the system SHALL leave that trade unchanged and SHALL NOT query the broker
  for it

#### Scenario: A trade without a broker order id is skipped

- **WHEN** a session is reconciled and a non-terminal trade has no broker order id
- **THEN** the system SHALL leave that trade unchanged

#### Scenario: Broker unavailable during reconciliation

- **WHEN** the broker cannot be reached or does not recognise an order while a session
  is being reconciled
- **THEN** the system SHALL leave the affected trade unchanged, SHALL continue
  reconciling the session's other trades, and SHALL NOT discard existing trade data

#### Scenario: Reconcile an unknown session

- **WHEN** a client reconciles a session id that does not exist
- **THEN** the system SHALL respond 404

### Requirement: Correct ledger cost basis from actual fills

When reconciliation of a buy trade produces a fill price that differs from the price
recorded for that trade at submission, the system SHALL correct the session's
open-position cost basis for that ticker so that the position's average cost reflects
the actual fill price rather than the pre-trade estimate. If the reconciled fill
price equals the previously recorded price, the cost basis SHALL be left unchanged.

#### Scenario: Fill price differs from the submitted estimate

- **WHEN** a buy trade is reconciled and the broker's actual fill price differs from
  the price recorded for that trade at submission, and the ticker is still held
- **THEN** the system SHALL adjust the open position's average cost so it reflects the
  actual fill price

#### Scenario: Fill price matches the estimate

- **WHEN** a buy trade is reconciled and the broker's fill price equals the price
  already recorded for that trade
- **THEN** the system SHALL leave the open position's cost basis unchanged

### Requirement: Scheduled reconciliation of all sessions' open orders

The system SHALL provide a scheduled entry point that reconciles the non-terminal
orders of every paper-trading session, so that order state and cost basis resolve
even when no client is viewing a session. This entry point SHALL be protected by the
same cron authorization used by other scheduled operations and SHALL reject requests
lacking a valid cron token. It SHALL also resolve, for each brokerage account, the
AI-portfolio order records that are not yet booked, booking each final fill into its
portfolio exactly once, so an order a run left unbooked is booked even when no later
run trades that portfolio. A failure to reconcile one session or account SHALL NOT
prevent the remaining ones from being reconciled. The operation SHALL report how many
sessions and trades were reconciled and how many order records were booked.

#### Scenario: Cron reconciles open orders across sessions

- **WHEN** the scheduled reconciliation entry point is invoked with a valid cron token
- **THEN** the system SHALL reconcile the non-terminal orders of all sessions and
  SHALL report the sessions and trades it reconciled

#### Scenario: Cron request without a valid token is rejected

- **WHEN** the scheduled reconciliation entry point is invoked without a valid cron
  token
- **THEN** the system SHALL reject the request and SHALL NOT reconcile any session

#### Scenario: One session's failure does not stop the rest

- **WHEN** reconciling one session fails during a scheduled run
- **THEN** the system SHALL continue reconciling the remaining sessions

#### Scenario: Deferred AI fill is booked by the scheduled reconciliation

- **WHEN** an AI-portfolio order a run left unbooked has since filled, and the scheduled reconciliation runs
- **THEN** the fill SHALL be booked into that portfolio exactly once and counted as a booked order record

### Requirement: Live session performance KPI summary

The system SHALL expose, on demand for a given paper-trading session, a summary of the session's live performance comprising: the current portfolio value (net asset value: cash plus open positions valued at current market quotes, net of cumulative transaction fees), the session's **unallocated (free) cash** (the current portfolio value less the market value of open positions), cumulative realised profit/loss, live unrealised profit/loss on open positions, cumulative transaction fees paid, the **daily average orders** (defined below), total return (as both an absolute money amount and a fraction), a risk-adjusted Sharpe ratio, the benchmark it is compared against, the benchmark's total return over the same period as a fraction, and the session's excess return over the benchmark as a fraction. The **absolute total return** SHALL be the current portfolio value minus the session's contributed capital (so a capital contribution raises both equally and is not counted as a gain). The **total return fraction** SHALL be **time-weighted**: it SHALL be computed from the session's contribution-adjusted daily return series (each day's return excluding any capital contributed that day) chained across the session's life, so that capital contributed mid-session does not inflate or dilute the reported return; for a session that has had no capital increase this time-weighted fraction SHALL equal the session's simple return of current value over its single contribution. The benchmark return SHALL be the fractional return of a buy-and-hold of the benchmark from the session's start to the latest available benchmark price, derived from the stored benchmark price series, and the excess return SHALL be the session's time-weighted return fraction minus the benchmark's return fraction. When the benchmark has insufficient stored prices to compute a return the benchmark return and excess return SHALL be reported as unavailable (no value) rather than failing the request.

The **daily average orders** SHALL be the session's total number of recorded orders (executed trades) divided by the number of recorded daily value snapshots for the session. When the session has no recorded daily value snapshots the daily average orders SHALL be reported as unavailable (no value) rather than dividing by zero.

Requesting the summary SHALL value the session's open positions against current quotes at request time (marking to market on load) rather than returning a stale stored valuation. A request for an unknown session SHALL fail as not found.

#### Scenario: Summary for a session with open positions

- **WHEN** a client requests the KPI summary for an existing session
- **THEN** the system SHALL mark the session's open positions to market and return the current portfolio value (net of transaction fees), the unallocated cash, realised P&L, unrealised P&L, cumulative transaction fees, the daily average orders (or an unavailable value when the session has no snapshots), total return (absolute and time-weighted fraction), the Sharpe ratio (or an unavailable Sharpe when history is insufficient), the benchmark return, and the excess return over the benchmark

#### Scenario: Unknown session

- **WHEN** a client requests the KPI summary for a session id that does not exist
- **THEN** the system SHALL respond with a not-found error and no summary

#### Scenario: Total return relative to allocated capital

- **WHEN** the KPI summary is computed
- **THEN** the absolute total return SHALL be the current portfolio value minus the session's contributed capital (its allocated capital), and the total return fraction SHALL be the session's time-weighted return across its life

#### Scenario: Capital contribution does not inflate the time-weighted return

- **WHEN** the KPI summary is computed for a session that received a capital contribution after it started
- **THEN** the time-weighted return fraction SHALL exclude the contributed cash (the contribution SHALL NOT appear as a gain), rather than rising simply because more capital was added

#### Scenario: Time-weighted return matches simple return without contributions

- **WHEN** the KPI summary is computed for a session that has never had its capital increased
- **THEN** the time-weighted return fraction SHALL equal the session's simple return of current value over its original allocated capital

#### Scenario: Unallocated cash reported

- **WHEN** the KPI summary is computed for a session
- **THEN** the summary SHALL include the session's unallocated (free) cash as the current portfolio value less the market value of the session's open positions

#### Scenario: Benchmark and excess return reported

- **WHEN** the KPI summary is computed and the benchmark has sufficient stored prices
- **THEN** the summary SHALL include the benchmark's fractional return over the session's period and the session's excess return (the session's time-weighted return fraction minus the benchmark's return fraction)

#### Scenario: Benchmark unavailable

- **WHEN** the KPI summary is computed but the benchmark has insufficient stored prices
- **THEN** the summary SHALL report the benchmark return and excess return as unavailable rather than failing the request

#### Scenario: Cumulative transaction fees reported

- **WHEN** a client requests the KPI summary for a session that has executed trades
- **THEN** the summary SHALL include the session's cumulative transaction fees as a non-negative money amount

#### Scenario: Daily average orders reported

- **WHEN** the KPI summary is computed for a session that has at least one recorded daily value snapshot
- **THEN** the summary SHALL include the daily average orders as the session's total number of recorded orders divided by the number of recorded daily value snapshots

#### Scenario: Daily average orders without snapshots

- **WHEN** the KPI summary is computed for a session that has no recorded daily value snapshots
- **THEN** the summary SHALL report the daily average orders as unavailable rather than failing the request or dividing by zero

### Requirement: Sharpe ratio from the session's daily NAV series

The system SHALL compute a session's Sharpe ratio from the session's own ordered series of daily net-asset-value returns (the recorded daily value snapshots), **adjusted so that a day on which capital was contributed excludes the contributed amount from that day's return** (the contribution is not treated as a gain), as the mean daily return in excess of a configurable risk-free rate (defaulting to zero) divided by the standard deviation of daily returns, annualised by the square root of a configurable number of trading days per year. The Sharpe ratio SHALL be reported as unavailable (no value) when the session has fewer than a configured minimum number of daily returns, or when the daily returns have zero standard deviation. The computation SHALL rely solely on the session's recorded daily NAV series and its recorded capital contributions and SHALL NOT fetch external price history.

#### Scenario: Sufficient history

- **WHEN** a session has at least the configured minimum number of daily returns with non-zero variation
- **THEN** the system SHALL report a Sharpe ratio equal to the annualised mean-over-standard-deviation of those daily returns

#### Scenario: Contribution day excluded from the return series

- **WHEN** the Sharpe ratio is computed for a session that received a capital contribution on a day in its snapshot series
- **THEN** that day's return SHALL exclude the contributed amount, so adding capital does not register as a daily gain in the Sharpe computation

#### Scenario: Insufficient history

- **WHEN** a session has fewer than the configured minimum number of daily returns
- **THEN** the system SHALL report the Sharpe ratio as unavailable rather than a computed value

#### Scenario: No volatility

- **WHEN** a session's daily returns have zero standard deviation
- **THEN** the system SHALL report the Sharpe ratio as unavailable rather than dividing by zero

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

### Requirement: Asset-class-aware transaction cost

The system SHALL charge an **asset-class-aware** transaction cost on every executed
trade it records for a paper-trading session, regardless of side (buy or sell),
matching the broker's real fee schedule: **equity (and any non-crypto) trades
SHALL incur no transaction cost**, and **crypto trades SHALL incur a fee equal to a
configurable percentage of the trade's executed notional** (the filled price, or
the quoted price when no fill price is available, times the traded quantity),
defaulting to 0.25%. The cost SHALL be applied at the single point where a trade is
recorded, so that no trade can be recorded without the correct cost being assessed,
and the system SHALL accumulate these costs per session as a cumulative,
non-negative transaction-fees total.

A session's current portfolio value SHALL be net of its cumulative transaction
fees: the value SHALL equal the allocated capital plus cumulative realised
profit/loss, minus cumulative transaction fees, plus live unrealised profit/loss
on open positions. Consequently the cash portion of the valuation and the daily
value snapshots SHALL reflect fees paid. The realised profit/loss recorded on an
individual closed position SHALL remain gross (derived from entry and exit prices
only) — transaction fees SHALL be tracked at the session level rather than folded
into per-position realised profit/loss.

When this model is first adopted, the system SHALL **restate historical fees** so
that every session's recorded fees and historical valuations reflect the new model
as if it had always applied, rather than preserving the retired flat per-trade fee:

- Each session's cumulative transaction-fees total SHALL be **recomputed** as the
  sum, over that session's recorded trades, of the asset-class-aware fee for each
  trade — **zero for equity (non-crypto) trades** and the **crypto fee percentage
  times the trade's executed notional** (its filled price when present, otherwise
  its recorded price, times its quantity) for crypto trades. A trade's asset class
  SHALL be determined from its instrument's recorded category.
- Each session's **recorded daily value snapshots SHALL be re-derived** so that the
  snapshot's portfolio value and cash reflect the recomputed (lower) cumulative fees
  as of that snapshot's date, and each snapshot's day-over-day profit and loss SHALL
  be recomputed consistently from the corrected values. A snapshot's positions value
  SHALL be unchanged. The restatement SHALL NOT re-quote prices or re-run valuation
  against the broker; it SHALL adjust the stored values by the change in cumulative
  fees only.
- The restatement SHALL be a one-time data migration that changes recorded values
  only (no table or column is added or removed), SHALL use a fixed crypto fee
  percentage captured in the migration (independent of any later change to the
  configured percentage), and SHALL be idempotent in effect (re-deriving from the
  trade ledger yields the same recomputed fees and snapshot values).

#### Scenario: Recording a trade charges the cost

- **WHEN** the system records an executed trade for a crypto asset
- **THEN** the session's cumulative transaction fees SHALL increase by the
  configured crypto fee percentage times the trade's executed notional
- **AND** a session that executes two crypto trades in a run SHALL accrue the fee
  for each

#### Scenario: Recording an equity trade charges no fee

- **WHEN** the system records an executed trade for an equity (non-crypto) asset
- **THEN** the session's cumulative transaction fees SHALL NOT increase

#### Scenario: Portfolio value is net of fees

- **WHEN** the system values a session that has accrued transaction fees
- **THEN** the reported current portfolio value SHALL subtract the session's
  cumulative transaction fees from what it would otherwise be

#### Scenario: Closed-position realised P&L stays gross

- **WHEN** a position is exited and its realised profit/loss is recorded
- **THEN** that per-position realised profit/loss SHALL be derived from entry and
  exit prices only and SHALL NOT be reduced by the transaction cost

#### Scenario: Historical fees restated under the new model

- **WHEN** the new fee model is adopted for a session that had recorded trades and
  fees under the retired flat per-trade fee
- **THEN** the session's cumulative transaction fees SHALL be recomputed to zero for
  its equity trades and the crypto fee percentage times notional for its crypto
  trades, replacing the previously accrued flat-fee total

#### Scenario: Historical value snapshots re-derived

- **WHEN** the historical fees are restated for a session that has recorded daily
  value snapshots
- **THEN** each snapshot's portfolio value and cash SHALL be increased by the
  reduction in cumulative fees as of that snapshot's date (its positions value
  unchanged), and its day-over-day profit and loss SHALL be recomputed from the
  corrected values

### Requirement: Rebalancing prompt informs the agent of transaction costs

The active rebalance prompt SHALL inform the agent that each executed trade incurs
a fixed transaction cost, so that the agent avoids churning small positions when
the expected benefit is below the cost of trading. This SHALL be delivered as a
new rebalance prompt version (per the versioned-prompt requirement); sessions
built after it becomes active SHALL freeze and use it, while already-built
sessions keep their frozen version.

#### Scenario: New sessions freeze the cost-aware prompt

- **WHEN** an AI build creates a session after the cost-aware rebalance prompt
  becomes the active version
- **THEN** the session SHALL freeze that version
- **AND** its rebalances SHALL present the agent with instructions that describe
  the per-trade transaction cost

### Requirement: Rebalancing prompt drives the trend-trading strategy

The active rebalance prompt SHALL instruct the agent to trade trend using the
technical context supplied per run, delivered as a new rebalance prompt version
(per the versioned-prompt requirement); sessions built after it becomes active
SHALL freeze and use it, while already-built sessions keep their frozen version.
The prompt SHALL give two-part instructions: (1) allocate among the supplied
candidates — which have already been hard-filtered to confirmed uptrends — by
conviction, using their trend indicators; and (2) for each current holding, judge
whether to sell, trim, or hold from its supplied indicator set and reversal flags.
The prompt SHALL retain the existing constraints (long-only, target weights sum to
approximately 1.0, per-trade transaction-cost discipline, crypto handled with
around-the-clock tickers, discovery and web-search caps) and SHALL NOT change the
AI output schema — omitting a holding or giving it an allocation of ~0 still means
sell/exit.

#### Scenario: New sessions freeze the trend-trading prompt

- **WHEN** an AI build creates a session after the trend-trading rebalance prompt becomes the active version
- **THEN** the session SHALL freeze that version
- **AND** its rebalances SHALL present the agent with instructions to allocate among trend-confirmed candidates and to judge each holding's sell/trim/hold from its technical indicators and reversal flags

#### Scenario: Trend-trading prompt preserves the output contract

- **WHEN** the trend-trading rebalance prompt is used for a run
- **THEN** the agent SHALL still return long-only target allocations summing to approximately 1.0, with an omitted or ~0-weight holding meaning exit, unchanged from the prior prompt version's output schema

### Requirement: Record and expose per-run trend-decision context

The system SHALL persist, per AI build or rebalance run **of a session that opted into the technical-indicator trend strategy**, the trend-decision context that shaped the candidates and holdings presented to the AI: the candidates that were **dropped by the trend gate** — each with its ticker and the reason it failed (which gate condition, or that it had no stored snapshot) — and the **indicator annotations handed to the AI** for the surviving candidates and for the current holdings (the indicator values and, for holdings, the reversal flags). This context SHALL be recorded on the AI-portfolio event alongside the run's reasoning and research transcript, and SHALL be captured best-effort so that a run which fails after the candidate/holdings assembly still persists the context gathered before the failure. A build run (which has no prior holdings) SHALL record the dropped candidates and the surviving-candidate annotations, with an empty holdings section. When a run performed no gating — because the session did not opt into the trend strategy (including a session frozen to a pre-trend prompt version) — the trend-decision context SHALL be absent (null) rather than fabricated.

The system SHALL include the persisted trend-decision context in the run detail returned for a single AI run, so a client can show what was filtered out and what was handed to the AI.

#### Scenario: Build records its trend-decision context

- **WHEN** an AI build of an opted-in session assembles its candidate universe under the trend gate
- **THEN** the recorded build event SHALL persist the candidates dropped by the gate (each with its reason) and the indicator annotations for the surviving candidates

#### Scenario: Rebalance records candidates and holdings context

- **WHEN** an AI rebalance of an opted-in session assembles candidates and holdings
- **THEN** the recorded rebalance event SHALL persist the dropped candidates with reasons, the surviving-candidate indicator annotations, and each holding's indicator values and reversal flags

#### Scenario: No context recorded for an opted-out session

- **WHEN** an AI run executes for a session that did not opt into the trend strategy
- **THEN** the recorded event SHALL persist no trend-decision context (absent)

#### Scenario: Context captured despite a mid-run failure

- **WHEN** an AI run of an opted-in session fails after candidate/holdings assembly but before completion
- **THEN** the recorded (failed) event SHALL still persist the trend-decision context gathered before the failure

#### Scenario: Run detail returns the trend-decision context

- **WHEN** a client requests a single AI run's detail
- **THEN** the returned detail SHALL include the run's persisted trend-decision context (dropped candidates with reasons and the indicator annotations handed to the AI), or absent when the run recorded none

### Requirement: Automatic stop-loss protection for opted-in sessions

The system SHALL provide a scheduled entry point that enforces automatic hard
stop-losses across every active AI-managed session that has the stop-loss enabled,
independently of the daily rebalance and intended to run more frequently than it. The
entry point SHALL be protected by the shared cron-token secret and SHALL reject a
request with a missing or invalid token.

For each such session, the system SHALL value each of the session's open positions
(taken from the session's position ledger) against its current market price and SHALL
**fully sell** any position whose current price is at or below its **stop-loss
trigger** — defined as the position's weighted-average cost reduced by the session's
frozen stop-loss threshold percentage (`avg_cost × (1 − stop_loss_pct)`). A position
whose current price is above its trigger SHALL be left unchanged. A session whose
stop-loss is disabled (including a session with no persisted stop-loss setting) SHALL
be skipped entirely. Equity positions SHALL be sold only while the equities market is
open; crypto positions MAY be sold at any time. When a position's current price cannot
be obtained, that position SHALL be left unchanged and the scan SHALL continue.

When the system stops out a position it SHALL record the sale through the same
execution path as any other exit: a trade marked with a **stop-loss signal type** and
**not attributed to any AI-portfolio event**, a run entry recording the stop-loss
execution, and a closed position with realized profit and loss; the per-trade
transaction cost SHALL be charged for the sale. The system SHALL send a best-effort
push notification for each stop-out; a failure to send the notification SHALL be
logged and SHALL NOT change or roll back the recorded sale, run, or closed position.

When a position is stopped out, the system SHALL record a per-session **quarantine**
for that ticker with an expiry a configured number of trading days in the future, so
that the automated rebalance does not immediately re-enter the position (see the
daily-rebalancing candidate-assembly requirement). A failure to process one session
SHALL NOT prevent the remaining sessions from being processed.

#### Scenario: Position below its trigger is stopped out

- **WHEN** the stop-loss scan runs and an opted-in session holds a position whose
  current price is at or below its weighted-average cost reduced by the session's
  stop-loss threshold
- **THEN** the system SHALL fully sell that position, record the sale, and realize its
  profit and loss

#### Scenario: Position above its trigger is held

- **WHEN** the stop-loss scan runs and a held position's current price is above its
  stop-loss trigger
- **THEN** the system SHALL leave that position unchanged

#### Scenario: Stop-loss disabled session is skipped

- **WHEN** the stop-loss scan runs and a session has the stop-loss disabled (or no
  persisted stop-loss setting)
- **THEN** the system SHALL not sell any of that session's positions on account of a
  stop-loss

#### Scenario: Equity stop-out deferred while the market is closed

- **WHEN** an equity position breaches its stop-loss trigger while the equities market
  is closed
- **THEN** the system SHALL not place the equity sell during that scan, while still
  stopping out any breached crypto positions

#### Scenario: Stop-out recorded as a non-AI exit

- **WHEN** the system stops out a position
- **THEN** the recorded trade SHALL be marked as a stop-loss sale with no AI-portfolio
  event reference, a run entry SHALL record the stop-loss execution, a closed position
  SHALL record the realized profit and loss, and the per-trade transaction cost SHALL
  be charged

#### Scenario: Stop-out quarantines the ticker

- **WHEN** the system stops out a position for a session
- **THEN** the system SHALL record a quarantine for that ticker on that session with an
  expiry a configured number of trading days ahead

#### Scenario: Stop-out sends a best-effort notification

- **WHEN** the system stops out one or more positions
- **THEN** the system SHALL send a push notification for the stop-out, and a failure to
  send it SHALL NOT roll back the recorded sale

#### Scenario: One session's failure does not stop the rest

- **WHEN** processing one session during a stop-loss scan fails
- **THEN** the system SHALL continue processing the remaining sessions

#### Scenario: Invalid cron token is rejected

- **WHEN** the stop-loss scan entry point is called without a valid cron token
- **THEN** the system SHALL reject the request and SHALL NOT sell any position

### Requirement: Multi-session comparison value history read

The system SHALL provide a read that returns, in a single response, the value history of multiple paper-trading sessions so they can be compared over time. The response SHALL include **every non-archived session** (active, paused, or stopped) — the same set as the default session listing, excluding soft-archived sessions. The sessions in the response SHALL be ordered by their **creation date, oldest first**, so the comparison chart has a stable, predictable order. For each included session the response SHALL carry: a stable session identifier, a display **label** (the session's portfolio name, falling back to its strategy key when the portfolio name is unresolved), its **allocated capital**, and its ordered list of value **points** — each point exposing at least the snapshot date and the session's total portfolio value on that date — sorted oldest date first. A session that has no value snapshots yet SHALL still be included with an empty points list. The read SHALL NOT require or accept a per-session identifier as input (it returns the comparison set as a whole).

#### Scenario: Comparison read returns each non-archived session's series

- **WHEN** a client requests the multi-session comparison value history and multiple non-archived sessions exist, each with value snapshots
- **THEN** the response SHALL contain one entry per non-archived session, each carrying the session's identifier, label, allocated capital, and its value points ordered oldest date first

#### Scenario: Sessions are ordered oldest-created first

- **WHEN** a client requests the multi-session comparison value history and multiple non-archived sessions exist
- **THEN** the sessions in the response SHALL be ordered by their creation date, oldest first

#### Scenario: Archived sessions are excluded

- **WHEN** a client requests the multi-session comparison value history and one or more sessions are archived
- **THEN** the response SHALL omit every archived session and include only the non-archived ones

#### Scenario: Session without snapshots is included with no points

- **WHEN** a client requests the multi-session comparison value history and a non-archived session has no value snapshots yet
- **THEN** the response SHALL still include that session with its identifier, label, and allocated capital, and an empty list of points

#### Scenario: Session label falls back to the strategy key

- **WHEN** a session in the comparison read has no resolvable portfolio name
- **THEN** that session's label SHALL be its strategy key rather than an empty value

### Requirement: Session risk and trade-effectiveness KPIs

The per-session KPI read SHALL additionally report a session's maximum drawdown, win rate, average win, average loss, best trade, and worst trade, each computed on read from data already recorded for the session and reported as absent (null) when its inputs are insufficient.

**Maximum drawdown** SHALL be the largest peak-to-trough decline in the session's portfolio value, expressed as a non-negative fraction of the running peak, computed over the session's daily value-snapshot series ordered by date: tracking the running maximum value and the deepest proportional drop below it. It SHALL be reported as absent when the session has no value snapshots, and SHALL be zero when the value series only ever rose (never declined below a prior peak).

**Win rate** SHALL be the fraction of the session's closed positions whose realized profit-and-loss is strictly greater than zero, expressed in [0, 1]. It SHALL be reported as absent when the session has no closed positions.

**Average win** SHALL be the mean realized profit-and-loss of the session's closed positions with realized P&L strictly greater than zero, and **average loss** SHALL be the mean realized profit-and-loss of the session's closed positions with realized P&L strictly less than zero. Average win SHALL be reported as absent when the session has no winning closed positions; average loss SHALL be reported as absent when it has no losing closed positions.

**Best trade** SHALL be the maximum, and **worst trade** the minimum, realized profit-and-loss across the session's closed positions. Both SHALL be reported as absent when the session has no closed positions.

These figures SHALL NOT change how value snapshots or closed positions are recorded, and SHALL require no new stored fields.

#### Scenario: Maximum drawdown from the value series

- **WHEN** the KPIs are read for a session whose daily value snapshots rise to a peak and then decline before partially recovering
- **THEN** the read SHALL report the maximum drawdown as the deepest peak-to-trough decline expressed as a fraction of the running peak

#### Scenario: Drawdown is zero for a monotonically rising series

- **WHEN** the KPIs are read for a session whose value snapshots never fall below a prior peak
- **THEN** the read SHALL report a maximum drawdown of zero

#### Scenario: Drawdown absent without snapshots

- **WHEN** the KPIs are read for a session that has no value snapshots
- **THEN** the read SHALL report the maximum drawdown as absent

#### Scenario: Win rate and trade averages from closed positions

- **WHEN** the KPIs are read for a session with a mix of winning and losing closed positions
- **THEN** the read SHALL report the win rate as the fraction of closed positions with realized P&L above zero, the average win as the mean realized P&L of the winners, the average loss as the mean realized P&L of the losers, the best trade as the maximum realized P&L, and the worst trade as the minimum realized P&L

#### Scenario: Trade metrics absent without closed positions

- **WHEN** the KPIs are read for a session that has no closed positions
- **THEN** the read SHALL report win rate, average win, average loss, best trade, and worst trade all as absent

#### Scenario: Average win or average loss absent when one side is empty

- **WHEN** the KPIs are read for a session whose closed positions are all winners (or all losers)
- **THEN** the read SHALL report a win rate and the populated side's average, and SHALL report the empty side's average (average loss when all winners, or average win when all losers) as absent

### Requirement: Rebalance sizes against the session's current value

An automated rebalance SHALL size its target weights against the session's **current
marked-to-market value** — the allocated capital adjusted by cumulative realised
profit/loss and transaction fees plus the live unrealised profit/loss of open positions,
equivalently the current market value of all open positions plus the session's
unallocated cash — rather than against the session's original frozen allocated capital,
**reduced by the reserved cash buffer** (see "Reserve a cash buffer when sizing orders").
The normalised target weights (which sum to approximately one, after any guardrail
enforcement) SHALL therefore be applied to the session's current equity net of the
reserved buffer, so that each target position value is a fraction of what the session is
worth now less the reserve. Realised and unrealised gains SHALL thereby be redeployed into
the target allocation on the next rebalance, and after losses the targets SHALL be sized to
the session's reduced equity rather than its original capital.

The target-weight delta model SHALL be otherwise unchanged: the system SHALL still trade
only the delta between each target position and the current position (a buy when the
target exceeds the current holding, a sell or full exit when it falls short), SHALL still
apply fractional sizing for crypto and whole-share sizing for equities, and SHALL still
enforce any configured risk guardrails on the weight vector before sizing.

The **initial build** SHALL continue to size positions against the session's allocated
capital (likewise reduced by the reserved cash buffer). Because at build time the session
holds no positions and has no profit/loss, its current value equals its allocated capital,
so build sizing is unaffected apart from the reserve; only the rebalance seam uses the
current-value base.

#### Scenario: Gains are redeployed on rebalance

- **WHEN** a session whose current value has grown above its allocated capital is
  rebalanced
- **THEN** the system SHALL size the target positions against the current (grown) value,
  so the gains are deployed into the target allocation rather than left idle as cash

#### Scenario: Targets sized down after losses

- **WHEN** a session whose current value has fallen below its allocated capital is
  rebalanced
- **THEN** the system SHALL size the target positions against the current (reduced)
  value rather than the original allocated capital

#### Scenario: Build still sizes against allocated capital

- **WHEN** a portfolio is first built (no positions, no profit/loss yet)
- **THEN** the system SHALL size the initial positions against the allocated capital,
  which equals the session's current value at that moment

#### Scenario: Sizing base is net of the reserved buffer

- **WHEN** a rebalance sizes positions against the current value
- **THEN** the system SHALL first reduce that value by the reserved cash buffer and apply
  the target weights to the net base, so the session retains a cash reserve for fees and
  slippage

#### Scenario: Delta model and guardrails unchanged

- **WHEN** a rebalance sizes positions against the current value
- **THEN** the system SHALL still trade only the delta between target and current
  positions and SHALL still enforce any configured risk guardrails on the target weights
  before sizing

### Requirement: Reserve a cash buffer when sizing orders

The AI executor SHALL reserve a **cash buffer** before sizing build or rebalance
orders, so that executed buys cannot claim the full value available and the
session's **unallocated cash is not driven negative** by fully deploying value
plus transaction fees and market-order fill slippage.

The reserved buffer SHALL be the **greater of**:

1. a **configurable percentage** of the sizing base (the allocated capital at
   build, the session's current marked-to-market value at rebalance), and
2. the **estimated transaction fees** for the run under the asset-class-aware fee
   model — **zero for equity orders**, and the **crypto fee percentage applied to
   the estimated crypto order notional** for the run (bounded above by the crypto
   fee percentage times the sizing base).

The sizing base SHALL be reduced by the reserved buffer **before** any target
weight is applied, so every per-ticker allocation is sized against the net
(post-buffer) base. The reserve SHALL be applied consistently at both the
initial build and every rebalance, and SHALL apply to a crypto-only rebalance's
crypto-scoped base as well. When the crypto fee percentage and the buffer
percentage are both zero, the reserve SHALL be zero and sizing SHALL be unchanged.

The buffer SHALL only shrink the base the executor sizes against; it SHALL NOT
change the target-weight delta model, guardrail enforcement, crypto-only
scoping, the `market_open` equity-skip, or the sells-before-buys phasing.

#### Scenario: Fully invested target leaves cash non-negative

- **WHEN** a session is rebalanced toward target weights that sum to
  approximately one
- **THEN** the executor SHALL size the target positions against the current
  value reduced by the reserved cash buffer, so that after the fees for the
  executed trades the session's unallocated cash is not negative

#### Scenario: Buffer is the greater of the percentage and the fee estimate

- **WHEN** the estimated fees for a run exceed the configured percentage of
  the sizing base
- **THEN** the executor SHALL reserve the fee estimate rather than the smaller
  percentage, and conversely SHALL reserve the percentage when it is the larger
  of the two

#### Scenario: Build reserves the buffer too

- **WHEN** a portfolio is first built
- **THEN** the executor SHALL size the initial positions against the allocated
  capital reduced by the reserved cash buffer, leaving a cash reserve rather than
  deploying the full allocated capital

#### Scenario: Zero cost and zero percentage disable the reserve

- **WHEN** the crypto fee percentage and the buffer percentage are both zero
- **THEN** the reserved buffer SHALL be zero and sizing SHALL match the behavior
  with no buffer

### Requirement: Rebalance submits sells before buys and gates buys on sell fills

During a rebalance, the system SHALL submit every sell (including full exits) before it submits any buy, and SHALL submit the buys only after the submitted sells have reached a terminal order state at the brokerage. Terminal states are filled, cancelled, and rejected; a cancelled or rejected sell counts as settled so it never blocks the run, and a rebalance with no sells to place SHALL proceed directly to its buys. The buys SHALL be submitted together once the sells have settled, rather than interleaved with the sells. This ordering guarantee holds regardless of the order in which tickers would otherwise be processed.

The wait for sells to settle SHALL be bounded by a configured timeout. If the timeout elapses before the submitted sells settle, the system SHALL NOT submit the dependent buys for that run; it SHALL record each withheld buy as not executed with a reason indicating the sells had not yet filled, and SHALL leave the executed sells in place so a later rebalance redeploys the freed cash. The system SHALL retry an order the brokerage rejects, up to a bounded number of attempts within the same run, before recording it as not executed.

All existing rebalance behavior SHALL be preserved: crypto-only scope, skipping equity orders while the equities market is closed, the risk-guardrail weight clamp, sizing against the session's current value, fractional crypto / whole-share equity sizing, and the recorded trade shape. When the brokerage fills orders synchronously (the offline stub), the submitted sells settle immediately and the buys proceed within the same run.

#### Scenario: Sells are submitted before any buy

- **WHEN** a rebalance needs to both sell some holdings and buy others
- **THEN** the system SHALL submit all of the sell orders before it submits any buy order

#### Scenario: Buys wait until sells have settled

- **WHEN** the sell orders have been submitted but have not yet reached a terminal state at the brokerage
- **THEN** the system SHALL withhold the buy orders until every submitted sell reaches a terminal state (filled, cancelled, or rejected)

#### Scenario: Synchronous broker completes the rebalance in one run

- **WHEN** the brokerage fills orders synchronously (the offline stub)
- **THEN** the submitted sells SHALL settle immediately and the system SHALL submit the buys in the same run, with the freed cash available to fund them

#### Scenario: Rebalance with no sells proceeds to buys

- **WHEN** a rebalance has only buy orders and no sells to place
- **THEN** the system SHALL submit the buys without waiting, since there is nothing to settle

#### Scenario: Fill-wait timeout withholds buys without failing the run

- **WHEN** the submitted sells do not settle before the configured fill-wait timeout elapses (for example, sells placed while the equities market is closed)
- **THEN** the system SHALL skip the dependent buys for that run, record each withheld buy as not executed with a "sells not yet filled" reason, and keep the executed sells so a later rebalance redeploys the freed cash

#### Scenario: Rejected order is retried

- **WHEN** the brokerage rejects a submitted order
- **THEN** the system SHALL resubmit it up to the bounded retry limit within the same run before recording it as not executed

### Requirement: Crypto-only rebalance scope

The system SHALL support a crypto-only rebalance that adjusts only a session's crypto
holdings and targets, leaving the session's equity positions untouched. When a
rebalance runs in crypto-only mode, the system SHALL restrict the candidate universe
and the holdings it acts on to crypto assets, regardless of the session's configured
asset scope, so that a session permitted to hold both equities and crypto still
rebalances only its crypto in this mode. The system SHALL NOT place any equity order
during a crypto-only rebalance, and SHALL NOT sell, trim, or add to equity positions.
Equity positions SHALL remain exactly as they were before the crypto-only run.

A crypto-only rebalance SHALL be recorded as skipped without invoking the agent when
the session has no crypto positions to act on and no deployable unallocated cash to buy
crypto (its free cash, net of the reserved cash buffer, is insufficient to fund a
crypto buy) — since it can then neither rotate existing crypto nor deploy cash into
crypto. This includes a crypto-scoped session (scope crypto or both) that currently
holds only equity shares and has no free capital. When the session holds crypto, or has
deployable cash to buy crypto, the run SHALL proceed.

#### Scenario: Mixed session rebalances only crypto

- **WHEN** a crypto-only rebalance runs for a session that holds both equities and
  crypto
- **THEN** the system SHALL place orders only for crypto assets and SHALL leave every
  equity position unchanged

#### Scenario: Candidates restricted to crypto

- **WHEN** the agent is invoked for a crypto-only rebalance
- **THEN** the candidate universe presented to the agent SHALL contain only crypto
  assets, even for a session whose asset scope permits equities

#### Scenario: No crypto means no agent run

- **WHEN** a crypto-only rebalance is requested for a session that neither holds nor
  targets any crypto
- **THEN** the system SHALL record the run as skipped and SHALL NOT invoke the agent

#### Scenario: Crypto-scoped session holding only shares with no free cash is skipped

- **WHEN** a crypto-only rebalance runs for a session whose configured scope includes
  crypto but which currently holds only equity shares and has no deployable unallocated
  cash to buy crypto
- **THEN** the system SHALL record the run as skipped without invoking the agent and
  SHALL place no orders, leaving the equity positions untouched

#### Scenario: Idle cash lets a crypto-scoped session deploy into crypto

- **WHEN** a crypto-only rebalance runs for a session whose configured scope includes
  crypto, holds no crypto yet, targets crypto, and has deployable unallocated cash
- **THEN** the system SHALL proceed with the run so the cash can be deployed into crypto

### Requirement: Crypto-only rebalance sizes against the crypto investable budget

In a crypto-only rebalance the system SHALL size crypto target weights against the
session's **crypto investable budget**, defined as the current market value of the
session's crypto positions plus the session's unallocated (free) cash — not against
the session's full allocated capital. The unallocated cash SHALL be the session's
derived free cash (allocated capital adjusted by realised profit/loss and fees, plus
unrealised position value, less the market value of all open positions). Sizing
against this budget SHALL allow the run both to rotate capital between existing crypto
positions and to deploy idle cash into crypto, while never drawing on capital tied up
in equity positions. The crypto-only run SHALL NOT size any position against the full
allocated capital.

#### Scenario: Weights applied to the crypto budget, not total capital

- **WHEN** a crypto-only rebalance sizes a crypto target for a session that also holds
  equities
- **THEN** the system SHALL compute the target position value from the crypto
  investable budget (crypto positions' market value plus unallocated cash), not from
  the session's full allocated capital

#### Scenario: Idle cash can be deployed into crypto

- **WHEN** a crypto-only rebalance runs for a session that holds unallocated cash and
  targets a larger crypto allocation
- **THEN** the system SHALL be able to buy crypto up to the crypto investable budget,
  including the unallocated cash

#### Scenario: Equity capital is never used for crypto

- **WHEN** a crypto-only rebalance sizes crypto positions
- **THEN** the capital tied up in the session's equity positions SHALL NOT be included
  in the crypto investable budget

### Requirement: Rebalance agent informed of the session's unallocated cash

The system SHALL provide the rebalance agent with the session's own derived
unallocated (free) cash in the account summary it receives, rather than a global or
broker-wide cash figure that does not reflect the individual session's capital. For a
crypto-only rebalance the account summary SHALL additionally convey the crypto
investable budget the agent's crypto weights will be sized against. The cash figure
presented to the agent SHALL be the session-derived unallocated cash described in
"Crypto-only rebalance sizes against the crypto investable budget".

#### Scenario: Account summary carries session cash

- **WHEN** the rebalance agent is invoked for a session
- **THEN** the account summary SHALL report the session's own derived unallocated
  cash rather than a shared broker-wide buying-power figure

#### Scenario: Crypto budget conveyed for crypto-only runs

- **WHEN** the rebalance agent is invoked for a crypto-only rebalance
- **THEN** the account summary SHALL additionally convey the crypto investable budget
  (crypto positions' market value plus unallocated cash)

### Requirement: Crypto-only rebalance uses a crypto-scoped prompt

A crypto-only rebalance SHALL use a rebalance prompt whose instructions make clear
that the agent is rebalancing only the session's crypto sleeve within the provided
crypto investable budget, and that equities will not be traded in this run. This
crypto-scoped prompt SHALL be stored as a versioned rebalance-prompt record under the
same versioning rules as the standard rebalance prompt (see "Versioned rebalancing
prompt stored in the database"); it SHALL NOT be a prompt hardcoded in application
code. A crypto-only run SHALL fail with a clear error, rather than invoking the agent
with an empty prompt, if its crypto-scoped prompt cannot be found.

#### Scenario: Crypto-only run uses the crypto-scoped prompt

- **WHEN** a crypto-only rebalance invokes the agent
- **THEN** the system SHALL use the crypto-scoped rebalance prompt, instructing the
  agent that only the crypto sleeve is being rebalanced within the crypto investable
  budget

#### Scenario: Missing crypto prompt fails cleanly

- **WHEN** a crypto-only rebalance runs and its crypto-scoped prompt cannot be found
- **THEN** the system SHALL fail the rebalance with an explicit error and SHALL NOT
  invoke the agent with an empty prompt

### Requirement: Per-session sector and category performance breakdown

The system SHALL expose, on demand for a given paper-trading session, a breakdown of
the session's performance grouped both by the held assets' **sector** and by their
**category**. For each group the system SHALL report: the cumulative realised
profit/loss of positions closed in that group, the live unrealised profit/loss of the
session's open positions in that group (marked to market at request time), the total
profit/loss of the group (realised plus unrealised), the current market value of the
group's open positions, and the group's return as a fraction (the group's total
profit/loss divided by the group's invested cost basis). When a group's invested cost
basis is zero the return SHALL be reported as unavailable (no value) rather than
failing the request or dividing by zero.

Grouping SHALL be resolved by joining the session's open and closed positions to the
asset catalogue on a normalised ticker (matching the catalogue's canonical casing). An
asset whose sector is not set (for example crypto and most funds) SHALL be grouped
under a dedicated "no sector" bucket in the by-sector breakdown; its category is still
used for the by-category breakdown. A position whose ticker no longer matches any
catalogue asset SHALL be grouped under a dedicated "unknown" bucket in both
breakdowns, so the breakdown never silently drops profit/loss. Every unit of the
session's realised and unrealised profit/loss SHALL be attributed to exactly one group
in each breakdown. A request for an unknown session SHALL fail as not found.

#### Scenario: Breakdown grouped by sector and category

- **WHEN** a client requests the sector/category performance breakdown for an existing
  session
- **THEN** the system SHALL return two groupings — one keyed by sector and one keyed by
  category — each listing, per group, the realised P&L, unrealised P&L, total P&L,
  market value, and return fraction

#### Scenario: Total P&L combines realised and unrealised

- **WHEN** a group contains both closed positions and open positions
- **THEN** the group's total P&L SHALL equal its realised P&L (from closed positions)
  plus its unrealised P&L (from open positions marked to market at request time)

#### Scenario: Open positions marked to market

- **WHEN** the breakdown is computed for a session with open positions
- **THEN** each open position's unrealised P&L and market value SHALL be valued against
  current quotes at request time rather than a stale stored valuation

#### Scenario: Assets without a sector are bucketed

- **WHEN** the session holds or has closed an asset that has no sector (such as crypto)
- **THEN** that asset's performance SHALL be attributed to a dedicated "no sector"
  bucket in the by-sector breakdown while still being attributed to its own category in
  the by-category breakdown

#### Scenario: Unknown tickers are bucketed, not dropped

- **WHEN** a session position's ticker does not match any catalogue asset
- **THEN** that position's performance SHALL be attributed to a dedicated "unknown"
  bucket in both breakdowns rather than being omitted

#### Scenario: Group return guards divide-by-zero

- **WHEN** a group's invested cost basis is zero
- **THEN** the group's return SHALL be reported as unavailable rather than failing the
  request

#### Scenario: Unknown session

- **WHEN** a client requests the breakdown for a session id that does not exist
- **THEN** the system SHALL respond with a not-found error and no breakdown

### Requirement: Increase a session's capital and record it as a contribution

The system SHALL let a client increase a running paper-trading session's capital by a positive amount, and SHALL record every capital contribution to a session (its amount and effective date) so the session's return analytics can distinguish invested growth from added cash. A session's **contributed capital** SHALL be the sum of all its recorded contributions; the session's original build-time allocated capital SHALL be treated as its first contribution (an existing session with no explicitly recorded contributions SHALL be treated as a single contribution equal to its allocated capital on its start date). Increasing a session's capital SHALL record a new contribution for the increase amount, raise the session's contributed capital by that amount, and make the added amount available as investable cash — so that the next rebalance can deploy it — without itself buying or selling any position. A client SHALL be able to read a session's contributed capital. Increasing capital SHALL be increase-only: a request with a non-positive amount SHALL be rejected, and no operation SHALL decrease a session's capital or withdraw funds. A request to increase the capital of an unknown session SHALL fail as not found.

#### Scenario: Increase a session's capital

- **WHEN** a client requests to increase an existing session's capital by a positive amount
- **THEN** the system SHALL record a capital contribution for that amount, raise the session's contributed capital by the amount, and increase the session's investable cash by the amount without buying or selling any position

#### Scenario: Added capital becomes investable

- **WHEN** a session's capital has been increased and the session's next rebalance runs
- **THEN** the rebalance SHALL size against the session's current value, which now includes the added cash, so the contribution can be deployed into holdings

#### Scenario: Non-positive increase rejected

- **WHEN** a client requests a capital increase of zero or a negative amount
- **THEN** the system SHALL reject the request and SHALL NOT change the session's capital or record a contribution

#### Scenario: Increase for an unknown session

- **WHEN** a client requests a capital increase for a session id that does not exist
- **THEN** the system SHALL respond with a not-found error and record no contribution

#### Scenario: Original capital is the first contribution

- **WHEN** a session's contributed capital is read and the session has no explicitly recorded contributions
- **THEN** the system SHALL treat the session's allocated capital as a single contribution on the session's start date, so its contributed capital equals its allocated capital

### Requirement: Consolidated daily-run learning snapshot

The system SHALL maintain a backend-only learning record that consolidates, for
each AI-managed paper-trading session (portfolio), a single row per calendar day
that ties together everything needed to learn offline from that day's AI trading
decision: the day's rebalancing result, the AI's reasoning, the technical-indicator
values the agent saw, the other opt-in signals the agent saw, the orders that were
actually filled including their filled price, and that day's profit and loss.

Each learning snapshot SHALL be keyed by session and calendar day (`run_date`, the
same calendar day in the same timezone used by the end-of-day snapshot job) and
SHALL also carry the session's portfolio identifier so records can be grouped per
portfolio. Recording SHALL be idempotent per session per day: re-running the
assembly on the same calendar day SHALL update that day's learning snapshot rather
than create a duplicate.

Each learning snapshot SHALL consolidate, from data already persisted elsewhere
(without re-computing technical indicators, re-fetching or re-scoring any signal, or
re-running the agent):

- a reference to the day's rebalancing run and its AI reasoning / result (target
  allocations, thesis, confidence, portfolio health) as produced by that run;
- the technical-indicator values handed to the agent for that run (per candidate,
  holding, and dropped candidate, including reversal flags) as recorded on the run;
- the **set of opt-in signals that were enabled for the run** — which of the
  available signals (for example the technical-indicator trend strategy, company
  fundamentals, news sentiment, and the price-ML direction signal) were in effect
  for that session's run — so a reader can tell which signals could have influenced
  the decision;
- the **per-ticker payloads the agent was shown for each enabled opt-in signal
  beyond the technical indicators** (for example the fundamentals block, the
  news-sentiment block, and the price-ML block), per candidate and per holding (and,
  for the gated signals, per dropped candidate), taken verbatim from what the run
  recorded, **including the explicit "unavailable" marker where a signal had no
  value for an asset**, so each day's decision is attributable to the signals that
  informed it;
- the run's outcome statistics (order counts, realized profit and loss, account
  snapshot, gate counts, and guardrail observations) as recorded on the run;
- the day's filled orders including each order's reconciled filled price, filled
  timestamp, order status, and the transaction fee assessed on that order when it
  was recorded, taken from the session's reconciled trade ledger for that day,
  together with the count of the day's filled orders and the day's total
  transaction fees so the day's trading activity and its cost are recorded
  explicitly for offline learning; and
- the day's profit and loss and valuation (total value, cash value, positions
  value, absolute and percent day's P&L, and the per-position breakdown) taken from
  that day's value snapshot.

The learning snapshot SHALL be **backend-only**: it SHALL NOT be exposed through any
read schema, read API, or frontend surface, mirroring the deliberate exclusion of
the machine-readable run statistics from the run-details read model. It exists for
export and offline learning only.

On a day a session has **no rebalancing run** (for example a skipped run, a weekend,
or a stocks-only session on a non-trading day) but **does** have a value snapshot,
the system SHALL still record a learning snapshot carrying that day's P&L and
valuation with the rebalancing, reasoning, indicator, signal, and order portions
absent (its recorded order count being zero and its recorded day's total transaction
fees being zero). On a day a session has **no value snapshot** (it was not selected
for the day), the system SHALL skip the session, recording no learning snapshot for
it.

Transaction fees recorded for a day SHALL be those assessed when the orders were
recorded; days whose orders predate per-order fee recording MAY report a zero or
unknown fee for those orders rather than recomputing them.

A run that enabled no opt-in signals beyond none at all, or that predates a given
signal, SHALL simply omit that signal from the recorded enabled set and its per-ticker
payloads rather than causing an error, so older snapshots and signal-free runs remain
valid.

#### Scenario: Learning snapshot consolidates a day's run

- **WHEN** the assembly runs for a session that had a rebalancing run and a value
  snapshot on the day
- **THEN** the system SHALL record one learning snapshot for that session and day
  containing the run's reasoning/result, the indicator values the run used, the run's
  outcome statistics, the day's filled orders with their reconciled filled prices, and
  the day's P&L and valuation

#### Scenario: Learning snapshot records the enabled signal set

- **WHEN** the assembly runs for a session whose run had one or more opt-in signals
  enabled
- **THEN** the recorded learning snapshot SHALL include the set of opt-in signals that
  were enabled for that run

#### Scenario: Learning snapshot records the per-ticker signal payloads

- **WHEN** the assembly runs for a session whose run attached opt-in signal blocks
  (beyond the technical indicators) to its candidates and holdings
- **THEN** the recorded learning snapshot SHALL include, per ticker, the signal payloads
  the agent was shown for each enabled signal, taken verbatim from what the run recorded

#### Scenario: Unavailable signal value is recorded as unavailable

- **WHEN** the assembly runs for a session whose run showed a signal as "unavailable"
  for an asset
- **THEN** the recorded learning snapshot SHALL preserve that "unavailable" marker for
  that asset rather than inventing a value or omitting the asset

#### Scenario: Run predating a signal omits it

- **WHEN** the assembly runs for a session whose run enabled no opt-in signals, or
  predates a given signal
- **THEN** the system SHALL record the snapshot with that signal omitted from the enabled
  set and per-ticker payloads rather than failing

#### Scenario: Learning snapshot records the day's order count

- **WHEN** the assembly runs for a session on a day it filled orders
- **THEN** the recorded learning snapshot SHALL include the count of the day's
  filled orders alongside the orders themselves

#### Scenario: Learning snapshot records per-order and per-day fees

- **WHEN** the assembly runs for a session on a day it filled orders that were
  recorded with their assessed transaction fees
- **THEN** the recorded learning snapshot SHALL include each filled order's assessed
  transaction fee and the day's total transaction fees

#### Scenario: Learning snapshot is idempotent per day

- **WHEN** the assembly runs twice on the same calendar day for a session
- **THEN** the system SHALL retain a single learning snapshot for that session and
  day, reflecting the latest run, rather than creating a duplicate

#### Scenario: Day with a value snapshot but no rebalancing run

- **WHEN** the assembly runs for a session that has a value snapshot for the day but
  had no rebalancing run that day
- **THEN** the system SHALL record a learning snapshot carrying the day's P&L and
  valuation with the rebalancing, reasoning, indicator, signal, and order portions absent
  and its recorded order count being zero

#### Scenario: Day with no value snapshot is skipped

- **WHEN** the assembly runs for a session that has no value snapshot for the day
- **THEN** the system SHALL record no learning snapshot for that session

#### Scenario: Learning snapshot is not exposed to clients

- **WHEN** a client reads a session, its run history, or any paper-trading read API
- **THEN** the learning snapshot SHALL NOT appear in any response

### Requirement: Scheduled assembly of daily-run learning snapshots

The system SHALL provide a dedicated trigger that assembles the consolidated
daily-run learning snapshots for the day's sessions. The trigger SHALL be a
cron-guarded endpoint protected by the shared cron-token secret and SHALL reject a
request with a missing or invalid token, recording nothing.

The assembly trigger SHALL be a **separate** job from both the rebalancing run and
the end-of-day value-snapshot (P&L) job, and SHALL be sequenced to run **after** the
end-of-day value-snapshot job so that the day's value snapshot exists and the
session's orders have been reconciled (their filled prices are known) before the
learning snapshot is assembled. The scheduling cadence and ordering relative to the
P&L job are a deployment concern (the cron schedule), not enforced by this endpoint.

The assembly SHALL select the day's sessions using the same selection semantics as
the end-of-day value-snapshot job (the sessions that were eligible to be snapshotted
that day). Assembly SHALL be best-effort per session: a failure assembling one
session's learning snapshot SHALL NOT abort the batch or prevent the remaining
sessions from being recorded.

#### Scenario: Assembly runs after the P&L job with a valid token

- **WHEN** the assembly trigger is called with a valid cron token after the day's
  value-snapshot job has run
- **THEN** the system SHALL assemble and record a learning snapshot for each selected
  session that has a value snapshot for the day, reading the day's reconciled orders,
  run data, and value snapshot

#### Scenario: Invalid cron token is rejected

- **WHEN** the assembly trigger is called without a valid cron token
- **THEN** the system SHALL reject the request and record no learning snapshots

#### Scenario: One session's failure does not abort the batch

- **WHEN** assembling one session's learning snapshot fails
- **THEN** the system SHALL continue assembling the remaining sessions and record
  their learning snapshots

### Requirement: Redeploy unexecutable target weight across executable targets

During an automated rebalance, when one or more of the AI's target positions cannot be
executed, the system SHALL redistribute the unexecuted targets' weight across the targets
that **can** be executed, rather than leaving that weight uninvested as cash. A target is
**unexecutable** for the run when the broker returns no usable price for it, or when its
share of the sizing base cannot fund the minimum tradable amount for its asset class (at
least one whole share for an equity, or the minimum crypto notional for a crypto asset).

The redeployment SHALL remain bounded by the reserved cash buffer (see "Reserve a cash
buffer when sizing orders"): the system SHALL NOT deploy capital below the reserved buffer,
so the session still retains its cash reserve for fees and slippage. When a session has
risk guardrails enabled, the redeployed weight vector SHALL still satisfy the configured
guardrail caps (per-asset, per-asset-class, and maximum invested fraction); weight that
cannot be placed without breaching a guardrail SHALL remain as cash, consistent with the
guardrail requirements. The redeployment SHALL preserve the existing delta model: the
system still trades only the delta between each resulting target position and the current
position, still uses whole-share sizing for equities and fractional sizing for crypto, and
still submits sells before buys.

When every target is unexecutable, or no executable target can absorb additional weight
without breaching the cash buffer or a guardrail, the system SHALL leave the residual as
cash rather than failing the run.

#### Scenario: An unpriceable target's weight is redeployed

- **WHEN** a rebalance has several target positions and one target cannot be priced by the
  broker
- **THEN** the system SHALL redistribute that target's weight across the targets that can
  be priced and executed, so the session's invested fraction reflects the executable
  targets rather than stranding the unpriceable target's weight as cash

#### Scenario: A target too small for one share is redeployed

- **WHEN** a target position's share of the sizing base cannot fund even one whole share of
  that equity (or the minimum crypto notional for a crypto target)
- **THEN** the system SHALL redistribute that target's weight across the targets that can be
  funded, rather than silently leaving that slice of capital uninvested

#### Scenario: Redeployment respects the reserved cash buffer

- **WHEN** unexecutable target weight is redeployed across the executable targets
- **THEN** the system SHALL NOT deploy capital below the reserved cash buffer, so the
  session still retains its cash reserve for fees and slippage

#### Scenario: Redeployment respects risk guardrails when enabled

- **WHEN** a session with risk guardrails enabled has unexecutable target weight to redeploy
- **THEN** the resulting target weights SHALL still satisfy the per-asset, per-asset-class,
  and maximum-invested guardrail caps, and any weight that cannot be placed without
  breaching a cap SHALL remain as cash

#### Scenario: All targets unexecutable leaves cash without failing

- **WHEN** no target in a rebalance can be executed (for example, none can be priced)
- **THEN** the system SHALL leave the capital as cash and complete the run without error,
  recording each target as not executed

### Requirement: Record a rebalance target that cannot be executed

When a rebalance cannot execute a target position, the system SHALL record that target as a
non-executed outcome with a clear reason (for example, that no price was available, or that
the target was too small to fund the minimum tradable amount), so that a `partial`-status
run is explainable from the recorded run statistics. The system SHALL NOT drop an
unexecutable target silently.

#### Scenario: A target too small for one share is recorded

- **WHEN** a target position cannot fund even one whole share (or the minimum crypto
  notional) and is therefore not traded
- **THEN** the system SHALL record that target as not executed with a reason indicating it
  was too small to fund the minimum tradable amount, rather than omitting it from the run's
  recorded outcomes

#### Scenario: An unpriceable target is recorded

- **WHEN** a target position cannot be priced by the broker
- **THEN** the system SHALL record that target as not executed with a reason indicating no
  price was available

### Requirement: Exclude known-unexecutable tickers from rebalance candidates

When assembling the candidate universe offered to the agent for a rebalance, the system
SHALL exclude tickers that are known to be unexecutable on the configured brokerage — for
example a listing the broker cannot price or trade — so that such a ticker is not
repeatedly re-selected as a target on every run. This exclusion applies to rebalance
candidate assembly and SHALL NOT change which already-held positions a rebalance may sell
or exit.

#### Scenario: A known-unexecutable ticker is not offered as a candidate

- **WHEN** a rebalance assembles the candidate universe for the agent and a ticker is known
  to be unexecutable on the configured brokerage
- **THEN** the system SHALL omit that ticker from the candidates offered to the agent, so it
  is not re-targeted every run

#### Scenario: Held positions are still actionable

- **WHEN** a ticker excluded from the rebalance candidates is already held by the session
- **THEN** the exclusion SHALL NOT prevent the rebalance from selling or exiting that held
  position

### Requirement: Learning feedback is a per-session opt-in frozen at build time

The system SHALL expose a per-session boolean option that controls whether the
session's rebalance agent is informed of its own recent prior-run outcomes, and a
per-session learning-window value (a number of recent days) that sets how many
recent outcomes are summarized. Both SHALL default to disabled / a configured
default window, SHALL be chosen when the session is built, and SHALL be frozen for
the life of the session — the same build-time-frozen pattern as the stop-loss and
risk-guardrail options and their parameters — so neither SHALL be changeable after
build. The window SHALL be meaningful only when learning feedback is enabled, and
when enabled without an explicit window the system SHALL apply a configured default
window. Sessions that predate these options SHALL be treated as having learning
feedback disabled, leaving their behavior unchanged. The build flow SHALL record the
chosen values on the session and SHALL NOT itself consume prior-run outcomes.

#### Scenario: Flag and window chosen at build and frozen

- **WHEN** an AI session is built with learning feedback enabled and a learning
  window
- **THEN** the session SHALL be persisted with learning feedback enabled and that
  window, and both values SHALL remain fixed for the life of the session

#### Scenario: Enabled without an explicit window uses the configured default

- **WHEN** an AI session is built with learning feedback enabled but no window
  specified
- **THEN** the session SHALL be persisted with learning feedback enabled and the
  configured default window

#### Scenario: Default and pre-existing sessions disabled

- **WHEN** an AI session is built without enabling learning feedback, or a session
  predates the option
- **THEN** learning feedback SHALL be disabled for that session and its rebalance
  prompt SHALL be unchanged from today's

### Requirement: Rebalance agent informed of recent prior-run outcomes

When a session has learning feedback enabled, the system SHALL provide that
session's rebalance agent with an advisory summary of its recent prior daily-run
outcomes, drawn from the session's consolidated daily-run learning snapshots (see
"Consolidated daily-run learning snapshot"), so the agent can take its own recent
results — and the cost of its own churn — into account when deciding the next
rebalance. The summary SHALL be built from the most recent snapshots for that
session, up to the session's frozen learning window, ordered most-recent-first, and
SHALL distill each snapshot into a compact per-day line that is **cost/churn-forward**:
it SHALL convey at least the net-of-fees realized profit/loss, the fees paid, and
the number of orders placed, followed by the end-of-day portfolio valuation; it MAY
additionally convey the day's return and notable gate/skip counts.

This summary SHALL be advisory context only: it SHALL NOT impose hard constraints
and SHALL NOT alter order sizing, risk guardrails, numeric clamps, or valuation.
Only the rebalance flow SHALL consume it. The distillation of snapshots into prompt
text SHALL be deterministic. When the session has learning feedback disabled, or
when the session has no daily-run snapshots, the rebalance prompt SHALL omit the
prior-outcomes section entirely and SHALL otherwise be unchanged.

#### Scenario: Recent outcomes included when enabled

- **WHEN** a session with learning feedback enabled and one or more daily-run
  snapshots is rebalanced
- **THEN** the rebalance prompt SHALL include an advisory section summarizing the
  most recent snapshots, up to the session's frozen window, ordered
  most-recent-first, each line leading with net-of-fees realized P&L, fees paid, and
  orders placed, followed by end-of-day valuation

#### Scenario: Disabled per session

- **WHEN** a session with learning feedback disabled is rebalanced
- **THEN** no daily-run snapshots SHALL be fetched for the prompt and the rebalance
  prompt SHALL omit the prior-outcomes section, leaving the prompt otherwise
  unchanged

#### Scenario: Window bounds the number of outcomes shown

- **WHEN** a session with learning feedback enabled has more daily-run snapshots
  than its frozen learning window
- **THEN** the prompt SHALL include only the most recent snapshots up to that
  session's window

#### Scenario: Enabled session with no snapshots

- **WHEN** a session with learning feedback enabled but no daily-run snapshots is
  rebalanced
- **THEN** the rebalance prompt SHALL omit the prior-outcomes section and SHALL
  otherwise be unchanged

#### Scenario: Advisory only, no effect on sizing or guardrails

- **WHEN** the prior-outcomes section is present in the rebalance prompt
- **THEN** it SHALL NOT change order sizing, risk guardrails, numeric clamps, or
  valuation, and the build flow SHALL NOT consume prior-run outcomes

### Requirement: Watchlist assets are a per-session opt-in frozen at build time

The system SHALL expose a per-session boolean option that controls whether the session's candidate
universe — the assets the AI may pick from on both the opening allocation and every later rebalance —
includes the watchlist stocks in addition to the assets of the session's universe. The option SHALL
default to disabled, SHALL be chosen when the session is built, and SHALL be frozen for the life of the
session — the same build-time-frozen pattern as the stop-loss, risk-guardrail, learning-feedback, and
company-fundamentals options — so it SHALL NOT be changeable after build. When the option is enabled, the
candidate universe SHALL be the union of the session's universe and the watchlist, each stock once; when
it is disabled, it SHALL be the session's universe only. Watchlist-membership assets admitted by the
option SHALL be subject to the same downstream treatment as universe-membership assets — the session's
asset scope, stop-loss quarantine, the trend gate (when the session opted in), eligibility, and the
unexecutable-ticker exclusion — with no relaxation. Sessions that predate this option SHALL be treated as
having it disabled, leaving their candidate universe unchanged. The build flow SHALL record the chosen
value on the session; the rebalance flow (which the opening allocation also runs through) SHALL be the
sole consumer that broadens the candidate universe.

#### Scenario: Option chosen at build and frozen

- **WHEN** an AI session is built with watchlist inclusion enabled
- **THEN** the session SHALL be persisted with watchlist inclusion enabled and that
  value SHALL remain fixed for the life of the session

#### Scenario: Default and pre-existing sessions exclude the watchlist

- **WHEN** an AI session is built without enabling watchlist inclusion, or a session predates the option
- **THEN** watchlist inclusion SHALL be disabled for that session and its candidate universe SHALL be the
  assets of its own universe only

#### Scenario: Opening allocation honors the frozen option

- **WHEN** a session built with watchlist inclusion enabled runs its opening
  allocation (an initial rebalance)
- **THEN** the candidate universe presented to the AI SHALL include the session's
  watchlist-membership assets, subject to the session's asset scope and the usual
  quarantine and trend gates

### Requirement: Price ML is a per-session opt-in frozen at build time

The system SHALL expose a per-session boolean option that controls whether the session's
rebalance agent is informed of the learned price-direction signal for its candidates and
holdings. The option SHALL default to **disabled**, SHALL be chosen when the session is
built, and SHALL be frozen for the life of the session — the same build-time-frozen
pattern as the company-fundamentals, learning-feedback, stop-loss, and risk-guardrail
options — so it SHALL NOT be changeable after build. Sessions that predate this option
SHALL be treated as having price ML disabled, leaving their behavior unchanged. The build
flow SHALL record the chosen value on the session and SHALL NOT itself train or infer any
model.

#### Scenario: Flag chosen at build and frozen

- **WHEN** an AI session is built with price ML enabled
- **THEN** the session SHALL be persisted with price ML enabled, and that value SHALL
  remain fixed for the life of the session

#### Scenario: Default and pre-existing sessions disabled

- **WHEN** an AI session is built without enabling price ML, or a session predates the
  option
- **THEN** price ML SHALL be disabled for that session and its rebalance prompt SHALL be
  unchanged from today's

### Requirement: News sentiment is a per-session opt-in frozen at build time

The system SHALL expose a per-session boolean option that controls whether the
session's rebalance agent is informed of recent news sentiment for its candidates
and holdings. The option SHALL default to **disabled**, SHALL be chosen when the
session is built, and SHALL be frozen for the life of the session — the same
build-time-frozen pattern as the company-fundamentals, learning-feedback, stop-loss,
and risk-guardrail options — so it SHALL NOT be changeable after build. Sessions that
predate this option SHALL be treated as having news sentiment disabled, leaving their
behavior unchanged. The build flow SHALL record the chosen value on the session and
SHALL NOT itself fetch or score news.

#### Scenario: Flag chosen at build and frozen

- **WHEN** an AI session is built with news sentiment enabled
- **THEN** the session SHALL be persisted with news sentiment enabled, and that value
  SHALL remain fixed for the life of the session

#### Scenario: Default and pre-existing sessions disabled

- **WHEN** an AI session is built without enabling news sentiment, or a session
  predates the option
- **THEN** news sentiment SHALL be disabled for that session and its rebalance prompt
  SHALL be unchanged from today's

### Requirement: Attribute portfolio-scoped AI spend to its session

A rebalance or initial-allocation run SHALL tag the LLM spend it generates with the originating paper-trading session and its portfolio, so the proxy's spend record can be attributed to that session. Runs that are not portfolio-scoped (the global recommender runs) SHALL NOT be attributed to any session or portfolio.

#### Scenario: Rebalance run tags its spend with the session and portfolio

- **WHEN** a rebalance (or initial-allocation) run executes while the model gateway is enabled
- **THEN** the spend recorded by the proxy for that run carries the session id and portfolio id (alongside the run trace id) as structured metadata

#### Scenario: Global runs are not attributed to a portfolio

- **WHEN** a recommender run executes
- **THEN** its spend is NOT tagged with any session id or portfolio id

#### Scenario: Attribution is inert when the gateway is disabled

- **WHEN** the model gateway is disabled (no proxy configured)
- **THEN** a rebalance run proceeds unchanged and stamps no spend metadata

### Requirement: Per-session AI cost KPI

The session performance KPIs SHALL include a cumulative AI cost in US dollars for the session, summed from the authoritative per-request cost recorded by the model proxy for that session's attributed runs. The cost source SHALL be configurable and optional: the KPI is a best-effort read that never prevents the other session KPIs from being computed.

#### Scenario: Cost reported when the source is configured and has spend

- **WHEN** the cost source is configured and the proxy has recorded spend attributed to the session
- **THEN** the session KPIs report `ai_cost_usd` as the sum of that attributed spend in USD

#### Scenario: No cost when the source is unconfigured

- **WHEN** the cost source is not configured
- **THEN** the session KPIs report `ai_cost_usd` as absent (no value), and all other KPIs are computed normally

#### Scenario: No cost when the session has no attributed spend

- **WHEN** the cost source is configured but no spend is attributed to the session yet
- **THEN** the session KPIs report `ai_cost_usd` as absent (no value)

#### Scenario: Cost read failure does not break the KPIs

- **WHEN** reading the cost source raises an error (e.g. the spend table is absent or unreachable)
- **THEN** the session KPIs report `ai_cost_usd` as absent (no value) and every other KPI is still returned

#### Scenario: Cost source connection string is never exposed

- **WHEN** session data or system status is returned to a client
- **THEN** the cost-source connection string is never included in any response

### Requirement: Session read exposes the rebalance cadence

The system SHALL include, in a session returned to a client — both when listing sessions and when reading a single session — its rebalance cadence (daily, weekly, or monthly), defaulting to daily when no explicit cadence was recorded.

#### Scenario: Session reports its rebalance cadence

- **WHEN** a client lists sessions or reads a single session
- **THEN** each returned session SHALL include its rebalance cadence, defaulting to daily when none was recorded

### Requirement: Rebalancing prompt reconciles multiple advisory signals

The system SHALL provide a **signal-reconciliation** section in the rebalance prompt,
delivered as a new rebalance prompt version (per the versioned-prompt requirement). When a
session is frozen on a prompt version at or after the reconciliation-aware version, its
rebalance prompt SHALL instruct the agent how to weigh the per-ticker advisory signal blocks
that may be attached (technical indicators, company fundamentals, news sentiment, and the
price-ML direction signal — whichever exist and are attached for that run):

- all attached signals are **advisory inputs to the agent's judgement**, never a mechanical
  weight tilt;
- when signals **converge** for a ticker, that SHALL be treated as strengthening the case
  for the corresponding action;
- when signals **conflict** for a ticker, the agent SHALL resolve the conflict in its
  reasoning and surface it in the thesis rather than silently following a single block or
  ignoring the disagreement;
- an **"unavailable"** marker on any signal SHALL be treated as absence of that signal for
  that ticker, not as a negative reading.

The reconciliation section SHALL be written **defensively** so that the prompt reads
correctly whether zero, one, or several signal blocks are actually attached for a run — a
session that enabled only one signal, or none, SHALL read correctly on the
reconciliation-aware version with nothing to reconcile. A session frozen on a prompt version
predating the reconciliation-aware version SHALL receive no reconciliation section and SHALL
behave exactly as it did before this change.

This requirement SHALL NOT change which signal blocks attach to candidates or holdings, the
per-session opt-in flags, the AI output schema, or any existing rebalance constraint
(long-only, target weights summing to approximately 1.0, per-trade transaction-cost
discipline, crypto handled with around-the-clock tickers, discovery and web-search caps); an
omitted or ~0-weight holding still means sell/exit.

#### Scenario: Reconciliation-aware prompt guides conflict handling

- **WHEN** a rebalance runs for a session frozen on the reconciliation-aware prompt version
  (or later) with two or more advisory signal blocks attached for a ticker
- **THEN** the prompt SHALL instruct the agent to weigh the signals as advisory inputs,
  treat convergence as strengthening the case, and resolve and surface any conflict in its
  reasoning rather than silently following one block

#### Scenario: Reconciliation-aware prompt reads correctly with one or no signals

- **WHEN** a rebalance runs for a session frozen on the reconciliation-aware prompt version
  with at most one signal block attached
- **THEN** the prompt SHALL still read correctly, with nothing to reconcile, and the run
  SHALL proceed unchanged from attaching that one (or no) signal

#### Scenario: Older sessions receive no reconciliation section

- **WHEN** a rebalance runs for a session frozen on a prompt version predating the
  reconciliation-aware version
- **THEN** the agent SHALL be given the prompt without any reconciliation section, unchanged
  from that frozen version's behavior

#### Scenario: Reconciliation-aware prompt preserves the output contract

- **WHEN** the reconciliation-aware rebalance prompt is used for a run
- **THEN** the agent SHALL still return long-only target allocations summing to
  approximately 1.0, with an omitted or ~0-weight holding meaning exit, unchanged from the
  prior prompt version's output schema

### Requirement: AI-portfolio orders are journaled and reconciled before each run

Every order an AI portfolio submits — during build, rebalance, close, stop-loss and scope-change
liquidation — SHALL be recorded before submission and booked through the order journal, so that
an order whose run fails after submission is still booked into that portfolio exactly once by
reconciliation. Before an AI-portfolio run submits any order, the system SHALL reconcile that
portfolio's unresolved orders. An AI-portfolio sell SHALL be refused, sending no order, when the
account holds fewer units than the sell quantity; the refusal SHALL be reported for that order
only and SHALL NOT abort the run.

#### Scenario: Run fails after submitting orders

- **WHEN** an AI rebalance submits orders and then fails before completing
- **THEN** the submitted orders' fills SHALL later be booked into that portfolio exactly once

#### Scenario: Reconciliation precedes trading

- **WHEN** an AI-portfolio run starts while the portfolio has an unresolved order
- **THEN** that order SHALL be reconciled before the run submits new orders

#### Scenario: Oversized AI sell is refused

- **WHEN** an AI rebalance wants to sell more units than the account holds
- **THEN** no order SHALL be sent for that sell, it SHALL be reported as not executed, and the
  rest of the run SHALL proceed

### Requirement: Crypto holdings follow the broker's coin-denominated fee

Because the broker charges its crypto buy fee in the coin received, the system SHALL record an
AI portfolio's crypto buy in its ledger at the quantity actually received — the filled quantity
reduced by the configured crypto fee rate — at the filled price, while still charging the fee to
the session's fees exactly once. The recorded trade SHALL keep the filled quantity. An
AI-portfolio crypto sell SHALL be capped at the quantity the broker account holds of that coin,
so a full exit is never refused because the ledger is marginally above the holding. Equity
booking SHALL be unchanged.

#### Scenario: Crypto buy is booked net of the fee

- **WHEN** an AI portfolio buys 1,000 ADA at $0.50 with a 0.25% crypto fee rate
- **THEN** its ledger SHALL hold 997.5 ADA at an average cost of $0.50, the trade SHALL record
  1,000 ADA, and the session's fees SHALL increase by $1.25

#### Scenario: Full crypto exit is capped at the holding

- **WHEN** an AI portfolio exits a coin whose ledger quantity is 0.0001 above the account's
  holding
- **THEN** the sell SHALL be submitted for the account's holding and SHALL NOT be refused

#### Scenario: Equity booking is unchanged

- **WHEN** an AI portfolio buys an equity
- **THEN** its ledger SHALL record the filled quantity

### Requirement: Broker minimum for crypto orders

The system SHALL NOT submit a crypto order worth less than $10 (the broker's minimum crypto order
value) from an AI-portfolio run; such a trade SHALL be skipped and reported as below the minimum.

#### Scenario: Tiny crypto rebalance is skipped

- **WHEN** a rebalance would buy $6 of SOL
- **THEN** no order SHALL be sent and the trade SHALL be reported as below the $10 minimum

### Requirement: Rebalance agent receives run context and recent headlines

Every AI-portfolio rebalance — stock and crypto prompts, for every session whatever its frozen
prompt version and whether or not it uses news sentiment — SHALL give the agent:

- a **run-context** section appended to the rendered input (like the guardrails and recent-outcomes
  sections) stating today's date in America/New_York and research guidance: check for material
  developments of the last 7 days before keeping or adding a name; include the current month and
  year in news searches; prefer the search results' top stories; check every result's date and
  disregard results older than the period being assessed; and remember that company fiscal years
  differ from calendar years;
- for each holding and candidate, `recent_headlines`: up to `NEWS_HEADLINES_PER_TICKER` (default
  3) newest news headlines about that ticker from the last `NEWS_HEADLINES_WINDOW_DAYS` (default 3)
  days, newest first, each with its headline, source and publication time, from the configured
  news source.

A ticker with no recent headlines, or whose fetch fails, SHALL omit the field; a headline fetch
SHALL never fail the run. `NEWS_HEADLINES_PER_TICKER` of 0 SHALL disable headlines. The section and
headlines are advisory context only and SHALL NOT change sizing, guardrails or valuation.

#### Scenario: Headlines without news sentiment

- **WHEN** a session without news sentiment rebalances and a holding has three headlines from today
- **THEN** that holding SHALL carry `recent_headlines` with those three headlines, newest first,
  with their dates and sources

#### Scenario: Existing frozen session gets the run context

- **WHEN** a session frozen on an earlier prompt version rebalances
- **THEN** its input SHALL end with the run-context section naming today's date

#### Scenario: News source failure does not fail the run

- **WHEN** the news source is unreachable during a rebalance
- **THEN** no ticker SHALL carry `recent_headlines` and the rebalance SHALL proceed

#### Scenario: Headlines disabled

- **WHEN** `NEWS_HEADLINES_PER_TICKER` is 0
- **THEN** no headlines SHALL be fetched or attached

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

### Requirement: AI-portfolio runs book only broker-confirmed fills

An AI-portfolio run — rebalance, close, stop-loss or scope-change liquidation — SHALL wait, bounded by the configured fill-wait timeout, for the orders it submitted to reach a final state at the broker, and SHALL then book into the portfolio only the orders the broker reports as **filled**, at the **filled quantity** and fill price the broker reports. An order that is still working, partly filled, or that the broker no longer reports when the wait ends SHALL NOT be booked by the run; its order record SHALL stay unbooked so that reconciliation books the actual fill exactly once when the order is final. Such an order SHALL still be reported on the run as sent, with its last known broker status.

Before a rebalance trades, the system SHALL determine which tickers the portfolio still has an unbooked, unresolved order for. It SHALL NOT submit an order for such a ticker in that run. It SHALL hold the ticker's weight — its target weight or its current holding, whichever is larger — as cash rather than redeploy it, and SHALL report the ticker as not executed because an earlier order is still open. The stop-loss scan SHALL likewise leave a position alone while the portfolio has an unbooked, unresolved order for it.

A stop-loss sell that is sent but not filled within the wait SHALL still record the stop-loss run and the ticker's quarantine. Its sale and realised profit/loss SHALL be booked by reconciliation once it fills. With an immediate-fill broker every order SHALL be filled and booked within the same run, exactly as before.

#### Scenario: Partial fill is booked at the filled quantity

- **WHEN** an AI rebalance buys 10 shares and the broker reports the order filled with 6 shares
- **THEN** the portfolio SHALL book 6 shares at the filled price, and its order record's booked quantity SHALL equal the filled quantity

#### Scenario: Order still working after the wait is left to reconciliation

- **WHEN** an AI-portfolio order is still working at the broker when the fill wait ends
- **THEN** the run SHALL NOT book it and SHALL report it as sent with its working status, and a later reconciliation SHALL book its actual fill once the order is final

#### Scenario: Ticker with an open order is not traded again

- **WHEN** a rebalance runs while the portfolio still has an unbooked, unresolved order for a ticker
- **THEN** no order SHALL be sent for that ticker in that run, its weight SHALL be held as cash, and it SHALL be reported as not executed because an earlier order is still open

#### Scenario: Pending stop-loss exit is not sent twice

- **WHEN** a stop-loss sell was sent but has not filled, and the next stop-loss scan finds the position still below its trigger
- **THEN** no second sell SHALL be sent for that position

#### Scenario: Unfilled stop-loss still quarantines the ticker

- **WHEN** a stop-loss sell is sent but has not filled when the wait ends
- **THEN** the stop-loss run and the ticker's quarantine SHALL be recorded, and the sale SHALL be booked by reconciliation once it fills

#### Scenario: Immediate-fill broker is unchanged

- **WHEN** the broker fills every order immediately (the offline stub)
- **THEN** every submitted order SHALL be booked within the same run at its filled quantity

### Requirement: Single-class builds store no asset-class cap

When an AI portfolio is built with the risk guardrails enabled and an asset scope of stocks only or crypto only, the system SHALL persist no maximum percentage per asset class for the session, whatever per-class value the build request carries; the other guardrail parameters SHALL be persisted as requested (or defaulted) unchanged. A build whose asset scope is both SHALL keep the existing behaviour: the requested per-class cap, or the configured default when none is given. A session that persisted no per-class cap SHALL apply no per-class limit, including after its scope is later widened to both.

#### Scenario: Stocks-only build drops the class cap

- **WHEN** a user builds a stocks-only AI portfolio with guardrails enabled and a maximum per asset class of 60%
- **THEN** the created session SHALL have the guardrails enabled with no maximum per asset class, and its other guardrail parameters as requested

#### Scenario: Two-class build keeps the default class cap

- **WHEN** a user builds an AI portfolio whose asset scope is both with guardrails enabled and no maximum per asset class given
- **THEN** the created session SHALL persist the configured default maximum per asset class

### Requirement: Equity class-share tickers at the brokerage boundary

The system SHALL translate an equity's canonical ticker to the brokerage's symbol form before every brokerage market-data or position lookup — single-symbol quotes (including the last-trade fallback), batched quotes, and single-position lookups — in the same way it already does for orders and crypto, so that a class-share ticker such as `BRK-B` is requested as `BRK.B`. Batched quote results SHALL be returned keyed by the canonical ticker the caller asked for. Tickers that need no translation SHALL be requested unchanged.

#### Scenario: A class-share equity can be priced

- **WHEN** the system requests a quote for `BRK-B`
- **THEN** the brokerage SHALL be asked for `BRK.B` and the returned price SHALL be attributed to `BRK-B`

#### Scenario: Batched quotes keep canonical keys

- **WHEN** the system requests batched quotes for `AAPL` and `BRK-B`
- **THEN** the brokerage SHALL be asked for `AAPL` and `BRK.B`, and the result SHALL be keyed by `AAPL` and `BRK-B`

#### Scenario: A class-share position can be looked up

- **WHEN** the system looks up the account position in `BRK-B`
- **THEN** the brokerage SHALL be asked for the position in `BRK.B`

### Requirement: Churn control is a per-session opt-in

The system SHALL let a client opt an AI portfolio into churn control when building it. The build request SHALL accept an opt-in flag and three values:
- **Minimum trade size:** in US dollars, default 100.
- **Drift band:** a weight fraction, default 0.02, meaning 2 percentage points.
- **Minimum holding period:** in whole days, default 5.

An omitted flag SHALL mean opted out, and an omitted value SHALL take its default. A value of 0 SHALL disable that individual rule. The system SHALL reject these values:
- a minimum trade size below 0 or above 1,000,000;
- a drift band below 0 or above 0.5;
- a minimum holding period below 0 or above 365 days, or one that is not a whole number.

The opt-in and the three values SHALL be persisted on the session. They SHALL be returned with the session's read data. They SHALL be frozen into the build's request payload like the other build options. A session built before this capability existed SHALL be treated as opted out, with the default values.

#### Scenario: Build opted in with defaults

- **WHEN** a client builds an AI portfolio with churn control enabled and no values
- **THEN** the session SHALL be persisted opted in with a minimum trade size of 100, a drift band of 0.02 and a minimum holding period of 5 days

#### Scenario: Build without the flag

- **WHEN** a client builds an AI portfolio without the churn-control flag
- **THEN** the session SHALL be persisted opted out

#### Scenario: Invalid value rejected

- **WHEN** a client builds an AI portfolio with a drift band of 0.8
- **THEN** the system SHALL reject the request as invalid and create no session

#### Scenario: Pre-existing session

- **WHEN** a session built before churn control existed is read
- **THEN** it SHALL report churn control off with the default values

### Requirement: Change a session's churn-control settings

The system SHALL let a client who may act on a session switch its churn-control opt-in on or off and change its three values at any time, using the same validation as the build. The change SHALL take effect from the session's next rebalance. It SHALL NOT alter the session's recorded trades, positions or value snapshots. A request for an unknown session SHALL fail as not found. A request with an out-of-range value SHALL be rejected and leave the settings unchanged.

#### Scenario: Turn churn control on for an existing session

- **WHEN** a client enables churn control on an opted-out session with a minimum trade size of 250
- **THEN** the session SHALL be persisted opted in with that value, and its next rebalance SHALL apply the rules

#### Scenario: Turn churn control off

- **WHEN** a client disables churn control on an opted-in session
- **THEN** the session's next rebalance SHALL trade exactly as a session that never opted in

#### Scenario: Unknown session

- **WHEN** a client changes churn control for a session id that does not exist
- **THEN** the system SHALL respond with a not-found error

#### Scenario: Out-of-range value

- **WHEN** a client sets a minimum holding period of -1
- **THEN** the system SHALL reject the request and leave the session's churn-control settings unchanged

### Requirement: Rebalance applies churn control to opted-in sessions

For a session opted into churn control, after the rebalance has sized every ticker into a planned order, the system SHALL hold back planned orders according to the rules below. Holding back means placing no order for that ticker this run. The checks SHALL be evaluated in this order, and the first rule that matches SHALL be the recorded reason:

1. **Minimum holding period:** a planned sell, whether a trim or a full exit, of a position opened fewer than the configured number of days before the run SHALL be held back. A position whose opening time is unknown SHALL NOT be held back by this rule.
2. **Drift band:** a planned buy or sell for a ticker the session already holds and that keeps a non-zero target weight SHALL be held back when the absolute difference between the position's current weight and its target weight is smaller than the drift band. Current weight is the position's value at the run's reference price divided by the sizing base. This rule does not apply to:
   - a new entry, meaning a ticker not currently held;
   - a full exit, meaning a held ticker whose target weight is zero;
   - a trim that brings a position down to the session's per-asset guardrail cap when the session opted into the risk guardrails.
3. **Minimum trade size:** a planned buy or sell whose notional is below the minimum trade size SHALL be held back, except a full exit of a held ticker whose target weight is zero.

A rule configured as 0 SHALL never hold back an order. When the session is not opted in, no rule SHALL apply, and the rebalance SHALL plan and place exactly the orders it would without this capability.

Churn control SHALL apply to the weekday rebalance, the crypto-only rebalance and the opening allocation. It SHALL NOT apply to stop-loss exits, closing a session, or liquidations caused by changing a session's asset scope.

When churn control holds back at least one planned sell, the system SHALL cap the remaining planned buys. Their total notional SHALL NOT exceed the session's free cash above the reserved cash buffer plus the notional of the sells still being placed. The system SHALL scale the buys down proportionally to fit, re-size each one to its tradable quantity, and drop any buy that falls below its minimum tradable amount or the minimum trade size. A dropped buy SHALL be recorded as held back for the cash cap.

#### Scenario: Recently opened position is not sold

- **WHEN** an opted-in session with a 5-day minimum holding period holds a position opened 2 days ago, and the AI drops it from the targets
- **THEN** the system SHALL place no sell for it this run and SHALL record it as held by the minimum holding period

#### Scenario: Small drift is not traded

- **WHEN** an opted-in session with a 0.02 drift band holds a position at 11.2% weight whose target weight is 10%
- **THEN** the system SHALL place no order for it this run

#### Scenario: Drift beyond the band is traded

- **WHEN** an opted-in session with a 0.02 drift band holds a position at 14% weight whose target weight is 10%
- **THEN** the system SHALL place the trim toward the target, subject to the other rules

#### Scenario: Small order is skipped but a full exit is not

- **WHEN** an opted-in session with a $100 minimum trade size plans a $40 buy for a new entry and a $60 full exit of a position dropped from the targets and opened more than the holding period ago
- **THEN** the system SHALL hold back the $40 buy and SHALL place the $60 exit

#### Scenario: Stop-loss is unaffected

- **WHEN** an opted-in session's position opened yesterday breaches its stop-loss
- **THEN** the stop-loss exit SHALL be placed regardless of the minimum holding period

#### Scenario: Held sell cannot fund buys

- **WHEN** churn control holds back a planned $2,000 sell, and the planned buys totalling $2,500 would have been funded by that sell plus $500 of free cash above the buffer
- **THEN** the system SHALL scale the buys down so they total no more than $500

#### Scenario: Not opted in

- **WHEN** a session that is not opted into churn control is rebalanced
- **THEN** the system SHALL place every planned order exactly as it would without churn control

### Requirement: Record orders held back by churn control

The system SHALL record every order churn control held back on the rebalance run, with:
- the ticker;
- the side;
- the rule that held it back (minimum holding period, drift band, minimum trade size, or cash cap);
- the notional the order would have had.

The record SHALL be exposed with the run's details in the AI run read data. Held-back orders SHALL NOT count as executed or not-executed orders. A run whose placed orders all executed SHALL keep a succeeded status even when churn control held some orders back. A run with no held-back orders, or whose session is not opted in, SHALL expose an empty or absent record.

#### Scenario: Holds exposed on the run

- **WHEN** a rebalance run held back a drift-band trim of AAPL and a minimum-trade-size buy of MSFT
- **THEN** reading that run SHALL return both, each with its ticker, side, rule and notional

#### Scenario: Holds do not make a run partial

- **WHEN** every order a rebalance placed executed and churn control held back two others
- **THEN** the run's status SHALL be succeeded

### Requirement: Close an AI portfolio only while its equity holdings can trade

The system SHALL let a client close an active AI-managed session. A close liquidates every open position recorded in the session's ledger, records the sells and their realized profit and loss against a close event, and stops the session.

The system SHALL reject a close while the US equity market is closed if the session's ledger holds at least one equity position. The rejection is a conflict response with the message "The market is closed — close this portfolio during market hours". A closed market can't fill an equity sell, so such a close would only queue orders for the next open while reporting the portfolio as closed.

A rejected close SHALL NOT create a close event, SHALL NOT submit any order, and SHALL NOT change the session's status.

The holdings the check reads SHALL be the session's ledger after any of the session's unbooked broker orders have been reconciled. This way, a fill that an earlier run placed but never recorded is counted.

The following closes SHALL be allowed at any time of day:
- a close of a session whose ledger holds only crypto positions;
- a close of a session whose ledger holds no positions at all.

When the market clock can't be read, the system SHALL treat the market as open and allow the close. This is the same default the session valuation and the dashboard market-state indicator use.

The system SHALL expose a read-only close-readiness read for a session. It reports:
- whether the equity market is open;
- whether the session's ledger holds any equity position;
- whether a close would currently be allowed.

The read uses the same market-clock rule as the close and has no side effects. In particular, it SHALL NOT reconcile orders.

The pre-existing close eligibility rules SHALL still apply: only active AI-managed sessions, and not while a rebalance is in flight.

#### Scenario: Close rejected while the market is closed and equities are held

- **WHEN** a client closes an active AI-managed session whose ledger holds an equity position while the equity market is closed
- **THEN** the system SHALL respond with a conflict whose message reads "The market is closed — close this portfolio during market hours"
- **AND** SHALL NOT create a close event, submit any order, or change the session's status

#### Scenario: Crypto-only portfolio closes outside market hours

- **WHEN** a client closes an active AI-managed session whose ledger holds only crypto positions while the equity market is closed
- **THEN** the system SHALL liquidate the crypto positions and stop the session

#### Scenario: Empty portfolio closes outside market hours

- **WHEN** a client closes an active AI-managed session whose ledger holds no positions while the equity market is closed
- **THEN** the system SHALL stop the session without submitting any order

#### Scenario: Close proceeds while the market is open

- **WHEN** a client closes an active AI-managed session that holds equity positions while the equity market is open
- **THEN** the system SHALL liquidate every ledger position, record the sells and realized profit and loss against a close event, and stop the session

#### Scenario: Unreadable market clock allows the close

- **WHEN** a client closes an active AI-managed session that holds equity positions and the market clock cannot be read
- **THEN** the system SHALL treat the market as open and proceed with the close

#### Scenario: Unbooked fills are reconciled before the check

- **WHEN** a client closes a session that has an equity buy which filled at the broker but was not yet booked to the ledger, while the equity market is closed
- **THEN** the system SHALL reconcile that order into the ledger before evaluating the market guard
- **AND** SHALL reject the close because the session now holds an equity position

#### Scenario: Close readiness reports a refused close

- **WHEN** a client reads the close readiness of a session that holds an equity position while the equity market is closed
- **THEN** the system SHALL report the market as closed, the session as holding equities, and a close as not currently allowed

#### Scenario: Close readiness reports an allowed close

- **WHEN** a client reads the close readiness of a session that holds only crypto positions, or holds equities while the market is open
- **THEN** the system SHALL report a close as currently allowed

### Requirement: No stock discovery while the universe has a target

While the universe of an AI portfolio has a target number of stocks, a stock the AI proposes that is in
none of the portfolio's own lists SHALL NOT be added to the universe and SHALL NOT be bought. The
rebalance SHALL continue with the other targets. Discovery of crypto SHALL stay unchanged.

#### Scenario: New stock with a target

- **WHEN** the AI proposes a stock that is not in the universe while the target is 130
- **THEN** the stock SHALL NOT be added or bought, and the rebalance SHALL finish

#### Scenario: No target

- **WHEN** the AI proposes a new tradable stock while no target is set
- **THEN** the stock SHALL be added as before

#### Scenario: Only the other universe has a target

- **WHEN** only the S&P 500 universe has a target and an AI portfolio with the S&P MidCap 400 universe proposes a new tradable stock
- **THEN** the stock SHALL be added to the S&P MidCap 400 universe

### Requirement: Universe of an AI portfolio

A user SHALL be able to choose the stock universe when building an AI portfolio; without a choice it SHALL
be the S&P 500. It SHALL be frozen for the life of the portfolio. The opening allocation and every
rebalance SHALL offer the AI only assets of the portfolio's own lists, within its asset scope: the stock
universe, the watchlist if included, and the Crypto universe. The prompt SHALL name the stock universe and
its index when the scope includes stocks.

#### Scenario: MidCap portfolio

- **WHEN** an AI portfolio with the S&P MidCap 400 universe, stocks and crypto in its scope and without the watchlist is rebalanced
- **THEN** the candidates SHALL be the stocks of that universe and the assets of the Crypto universe, and no stock that is only in another list

#### Scenario: Universe not given

- **WHEN** a client builds an AI portfolio without naming a universe
- **THEN** the portfolio SHALL have the S&P 500 universe

#### Scenario: Scope changed later

- **WHEN** the scope of a stocks-only portfolio is changed to stocks and crypto
- **THEN** its next rebalance SHALL also offer the assets of the Crypto universe

### Requirement: New stocks join the portfolio's universe

A new stock an AI portfolio discovers SHALL join the stock universe of that portfolio, and new crypto SHALL
join the Crypto universe. A stock that is already
stored because of another list SHALL join it without a second record. A stock that this universe cannot
take, because it is on the watchlist and the universe is the S&P 500, SHALL NOT be added or bought.

#### Scenario: Discovery by a MidCap portfolio

- **WHEN** an AI portfolio with the S&P MidCap 400 universe proposes a new tradable stock and that universe has no target
- **THEN** the stock SHALL join the S&P MidCap 400 universe only

#### Scenario: Discovery of crypto

- **WHEN** an AI portfolio with the S&P MidCap 400 universe and crypto in its scope proposes a new tradable coin
- **THEN** the coin SHALL join the Crypto universe only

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
