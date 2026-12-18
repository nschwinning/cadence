## ADDED Requirements

### Requirement: Booked quantity is recorded

Whenever an order record is marked booked, the system SHALL record on it the quantity that was booked into the owner's ledger as the trade quantity. That quantity is before any crypto fee deduction applied to the position, and it is recorded in the same unit of work as the booking. Administrator orders SHALL record a booked quantity of zero, because they are never booked into a ledger. Records booked before this requirement existed SHALL take their booked quantity from the matching recorded trade where one exists; otherwise their booked quantity SHALL be unknown, and they SHALL NOT be treated as fill drift.

#### Scenario: AI portfolio books the requested quantity

- **WHEN** an AI portfolio books a buy of 10 shares whose order the broker has accepted but not yet filled
- **THEN** the order record SHALL show a booked quantity of 10

#### Scenario: Bot books its fill

- **WHEN** a bot books a fill of 4 shares
- **THEN** the order record SHALL show a booked quantity of 4

#### Scenario: Corrective order

- **WHEN** a Restore purchase is marked booked
- **THEN** its booked quantity SHALL be 0

### Requirement: Settle booked orders

The system SHALL bring every booked order record whose broker status was not final when it was booked up to date. To do so, it SHALL look the order up at the broker by its client order id and record the final status, filled quantity and average fill price once the broker reports the order as filled, cancelled, expired, rejected or replaced. Settling SHALL change no ledger. It SHALL run as part of every reconciliation pass, for that pass's scope, and SHALL process a bounded number of records per pass, oldest first. A failure to settle one record SHALL NOT prevent the others or the reconciliation. A record whose status was already final when booked SHALL count as settled at booking.

When a settled record's booked quantity differs from its final filled quantity by more than a small tolerance, the record SHALL be flagged as **fill drift**.

#### Scenario: Accepted order later fills partly

- **WHEN** an AI portfolio booked a buy of 10 while the order was accepted, and the broker later reports it cancelled after filling 6
- **THEN** the next reconciliation pass SHALL record the status cancelled and filled 6, and flag the record as fill drift

#### Scenario: Settling changes no ledger

- **WHEN** a record is settled
- **THEN** no AI-portfolio ledger, bot position, trade or cash SHALL change

#### Scenario: Order still working

- **WHEN** a booked order is still open at the broker during a reconciliation pass
- **THEN** it SHALL stay unsettled for a later pass

#### Scenario: Broker lookup fails for one record

- **WHEN** looking up one booked record fails
- **THEN** the other records SHALL still be settled and the reconciliation SHALL complete
