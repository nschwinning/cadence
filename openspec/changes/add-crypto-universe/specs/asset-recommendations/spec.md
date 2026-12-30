## MODIFIED Requirements

### Requirement: Queue a recommendation run

The system SHALL accept a request for asset recommendations with the number of assets wanted and
optionally a category (stock or crypto) and a target: `universe` (the default) or `watchlist`. It SHALL
reject any other category, one that does not fit the universe, and crypto for the watchlist. It SHALL
queue the run and answer at once (202) with its identifier, status and target. Only one run SHALL execute
at a time; while one is in flight, the system SHALL return that run instead of starting another.

#### Scenario: Queue a run

- **WHEN** a client requests recommendations with a valid requested count and
  the category of the universe, or none
- **THEN** the system SHALL create a queued run targeting the universe (the
  default) and respond 202 with the run id and status

#### Scenario: Queue a watchlist run

- **WHEN** a client requests recommendations targeting the watchlist with a valid
  count and the stock category
- **THEN** the system SHALL create a queued watchlist-targeted run and respond
  202 with the run id, status, and target

#### Scenario: Reject an invalid request

- **WHEN** a client requests recommendations with an invalid count, a category
  other than stock or crypto, a watchlist target with a non-stock category, crypto for a stock
  universe, or stocks for the Crypto universe
- **THEN** the system SHALL respond 422 and SHALL NOT create a run

#### Scenario: A run is already in progress

- **WHEN** a client queues a run while another run is still executing
- **THEN** the system SHALL return the already-running run and SHALL NOT start a concurrent run

### Requirement: Universe of a recommendation run

A run for a universe SHALL name it; without one it SHALL be the S&P 500. The run SHALL report its universe,
its prompt SHALL name the universe and its index, if it has one, and eligible assets SHALL join that
universe. A run for the Crypto universe SHALL suggest only crypto and a run for a stock universe only
stocks, also without a category. The system SHALL reject any other asset the AI proposes. Runs recorded
before this change SHALL keep their universe and results.

#### Scenario: Run for the second universe

- **WHEN** a client requests stocks for the S&P MidCap 400 universe while it has no target
- **THEN** the system SHALL queue a run for it, and eligible stocks SHALL join that universe only

#### Scenario: No universe named

- **WHEN** a client requests recommendations without naming a universe or the watchlist
- **THEN** the run SHALL be for the S&P 500 universe

#### Scenario: Run for crypto

- **WHEN** a client requests recommendations for the Crypto universe without naming a category
- **THEN** the system SHALL queue a run whose prompt asks only for crypto and names no index and no sector, and eligible crypto SHALL join the Crypto universe

#### Scenario: Crypto proposed for a stock universe

- **WHEN** the AI proposes `ETH-USD` in a run for the S&P 500 universe
- **THEN** the run SHALL record it as rejected and SHALL NOT store it

### Requirement: Recommendations exclude assets already in the universe

The recommender SHALL be given the set of tickers the target cannot take: its own assets and, because the S&P 500 universe and the watchlist share no stock, the stocks of the other one of these two.
It SHALL be instructed not to propose any of them. The system SHALL still de-duplicate server-side as a
safety net, so a ticker is never added twice to a list and never stored twice, regardless of what the
agent returns or which target the run has.

#### Scenario: Existing tickers are excluded in the prompt

- **WHEN** a recommendation run starts while the target already contains assets
- **THEN** the prompt sent to the agent SHALL list those tickers as excluded and instruct the agent not to
  propose them

#### Scenario: A duplicate is never added

- **WHEN** the agent nonetheless proposes a ticker that the target cannot take
- **THEN** the system SHALL skip it as a duplicate rather than adding it again

#### Scenario: Stock of another list

- **WHEN** a run for the watchlist proposes a stock that is only in the S&P MidCap 400 universe
- **THEN** the stock SHALL join the watchlist without a second record and SHALL stay in the universe

### Requirement: No stock runs for the universe while a target is set

While a stock universe has a target number of stocks, the system SHALL reject a request for a run for that
universe with 409 and a message that names the monthly update as the reason, and SHALL NOT create a run.
Runs for the Crypto universe SHALL stay possible. A run that started before the target was set SHALL
finish.

#### Scenario: Stocks requested

- **WHEN** an administrator requests a run for stocks for a universe with the target 130
- **THEN** the system SHALL answer 409 and SHALL NOT create a run

#### Scenario: Crypto only

- **WHEN** an administrator requests a run for the Crypto universe while both stock universes have a target
- **THEN** the system SHALL queue the run

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off and requests a universe run for stocks
- **THEN** the system SHALL queue the run

#### Scenario: Other universe has a target

- **WHEN** only the S&P 500 universe has a target and an administrator requests stocks for the S&P MidCap 400 universe
- **THEN** the system SHALL queue the run
