## ADDED Requirements

### Requirement: Universe of a recommendation run

A run for a universe SHALL name it; without one it SHALL be the S&P 500. The run SHALL report its universe,
its prompt SHALL name the universe and its index, and eligible stocks SHALL join that universe.

#### Scenario: Run for the second universe

- **WHEN** a client requests stocks for the S&P MidCap 400 universe while it has no target
- **THEN** the system SHALL queue a run for it, and eligible stocks SHALL join that universe only

#### Scenario: No universe named

- **WHEN** a client requests recommendations without naming a universe or the watchlist
- **THEN** the run SHALL be for the S&P 500 universe

## MODIFIED Requirements

### Requirement: Recommendations exclude assets already in the universe

The recommender SHALL be given the set of tickers the target cannot take: its own assets and crypto and,
because the S&P 500 universe and the watchlist share no stock, the stocks of the other one of these two.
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

While a universe has a target number of stocks, the system SHALL reject a request for a run for that
universe that includes stocks or names no category, with 409 and a message that names the monthly update
as the reason, and SHALL NOT create a run. Runs for crypto only SHALL stay possible. A run that started
before the target was set SHALL finish.

#### Scenario: Stocks requested

- **WHEN** an administrator requests a run for stocks for a universe with the target 130
- **THEN** the system SHALL answer 409 and SHALL NOT create a run

#### Scenario: Crypto only

- **WHEN** an administrator requests a run for crypto for a universe with the target 130
- **THEN** the system SHALL queue the run

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off and requests a universe run for stocks
- **THEN** the system SHALL queue the run

#### Scenario: Other universe has a target

- **WHEN** only the S&P 500 universe has a target and an administrator requests stocks for the S&P MidCap 400 universe
- **THEN** the system SHALL queue the run
