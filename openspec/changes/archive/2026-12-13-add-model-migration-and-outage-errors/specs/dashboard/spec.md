## MODIFIED Requirements

### Requirement: Automation summary in the overview

The overview SHALL include an automation summary describing the health of the AI run automation: the most recent rebalance run with its status and time, whether a run is currently in flight, the count of failed runs within the selected range, and the approximate next scheduled run derived from the fixed daily rebalance cron times. The next-run approximation SHALL be presented as approximate and MAY ignore market holidays. The summary SHALL also list the **failing sessions** — active sessions whose most recent rebalance run failed — each with its id, display name, model, whether that model is retired, the run's error and its time; and the **sessions on retired models** — active sessions whose model is retired — each with its id, display name and model. Both lists SHALL be independent of the dashboard range.

#### Scenario: Automation health reported

- **WHEN** the overview is requested
- **THEN** it SHALL report the latest rebalance run's status and time, whether a run is in flight, the failed-run count within the range, and an approximate next run time

#### Scenario: Failing session listed with its error

- **WHEN** an active session's latest rebalance run failed because its model was rejected by the provider
- **THEN** the summary SHALL list that session with its model and the run's error

#### Scenario: Recovered session not listed

- **WHEN** an active session's earlier run failed but its most recent rebalance run succeeded
- **THEN** the summary SHALL NOT list it as failing

#### Scenario: Retired-model sessions listed

- **WHEN** two active sessions use a retired model
- **THEN** the summary SHALL list both with their model, and SHALL NOT list sessions on non-retired models

## ADDED Requirements

### Requirement: Overview degrades when the broker is unreachable

When the brokerage cannot be reached, the overview SHALL still respond within a bounded time instead of waiting on repeated brokerage timeouts. It SHALL value each session from its latest end-of-day snapshot (falling back to its cost basis when it has no snapshot) rather than live prices, and SHALL report `broker_reachable` as false so clients can label the figures as last-known. When the brokerage is reachable `broker_reachable` SHALL be true and valuation SHALL be unchanged.

#### Scenario: Outage degrades instead of hanging

- **WHEN** the overview is requested while the brokerage is unreachable
- **THEN** the system SHALL respond promptly with snapshot-based values and `broker_reachable` false

#### Scenario: Normal operation unchanged

- **WHEN** the brokerage is reachable
- **THEN** the overview SHALL report `broker_reachable` true with live valuation exactly as before
