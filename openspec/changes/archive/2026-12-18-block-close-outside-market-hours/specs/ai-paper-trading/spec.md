## ADDED Requirements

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
