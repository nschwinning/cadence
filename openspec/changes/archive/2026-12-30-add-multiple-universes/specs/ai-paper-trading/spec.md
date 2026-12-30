## ADDED Requirements

### Requirement: Universe of an AI portfolio

A user SHALL be able to choose the universe when building an AI portfolio; without a choice it SHALL be the
S&P 500. It SHALL be frozen for the life of the portfolio. The opening allocation and every rebalance SHALL
offer the AI only assets of the portfolio's own lists and crypto, within its asset scope, and the prompt
SHALL name the universe and its index.

#### Scenario: MidCap portfolio

- **WHEN** an AI portfolio with the S&P MidCap 400 universe and without the watchlist is rebalanced
- **THEN** the candidates SHALL be the stocks of that universe and crypto, and no stock that is only in another list

#### Scenario: Universe not given

- **WHEN** a client builds an AI portfolio without naming a universe
- **THEN** the portfolio SHALL have the S&P 500 universe

### Requirement: New stocks join the portfolio's universe

A new stock an AI portfolio discovers SHALL join the universe of that portfolio. A stock that is already
stored because of another list SHALL join it without a second record. A stock that this universe cannot
take, because it is on the watchlist and the universe is the S&P 500, SHALL NOT be added or bought.

#### Scenario: Discovery by a MidCap portfolio

- **WHEN** an AI portfolio with the S&P MidCap 400 universe proposes a new tradable stock and that universe has no target
- **THEN** the stock SHALL join the S&P MidCap 400 universe only

## MODIFIED Requirements

### Requirement: Benchmark index catalog

The system SHALL offer a fixed catalog of selectable market benchmark indexes to compare a session with. The catalog SHALL comprise: S&P 500, Dow Jones Industrial Average, NYSE Composite, Nasdaq Composite, Nasdaq-100, Russell 2000, S&P 100, S&P MidCap 400, and Wilshire 5000. Each catalog entry SHALL have a stable identifier used to reference it from a session, a human-readable display name, and a market-data symbol the system uses to fetch its prices. A client SHALL be able to read the catalog so it can present the available benchmarks for selection. A session SHALL reference a benchmark only by a catalog identifier; a value outside the catalog SHALL be rejected.

#### Scenario: Read the benchmark catalog

- **WHEN** a client requests the benchmark catalog
- **THEN** the system SHALL return the fixed set of benchmark indexes, each with its identifier and display name

#### Scenario: Only catalog benchmarks are accepted

- **WHEN** a request selects a benchmark identifier that is not in the catalog
- **THEN** the system SHALL reject the request rather than accept an unknown benchmark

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
