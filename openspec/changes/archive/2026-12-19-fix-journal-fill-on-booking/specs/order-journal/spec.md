## MODIFIED Requirements

### Requirement: Settle booked orders

The system SHALL bring every booked order record whose broker status was not final when it was booked up to date. To do so, it SHALL look the order up at the broker by its client order id and record the final status, filled quantity and average fill price once the broker reports the order as filled, cancelled, expired, rejected or replaced. Settling SHALL change no ledger. It SHALL run as part of every reconciliation pass, for that pass's scope, and SHALL process a bounded number of records per pass, oldest first. A failure to settle one record SHALL NOT prevent the others or the reconciliation.

When an order is booked with a final broker status together with the broker's fill, the booking SHALL record that final status, filled quantity and average fill price on the record in the same unit of work, and the record SHALL count as settled at booking. A booking that does not carry the broker's fill SHALL leave the record unsettled for the settle pass, so a record is never settled with the status or fill it had at submission. Booked records that were settled while still carrying a non-final broker status SHALL be returned to the settle pass once, so the next reconciliation records their real fill.

When a settled record's booked quantity differs from its final filled quantity by more than a small tolerance, the record SHALL be flagged as **fill drift**.

#### Scenario: Accepted order later fills partly

- **WHEN** an AI portfolio booked a buy of 10 while the order was accepted, and the broker later reports it cancelled after filling 6
- **THEN** the next reconciliation pass SHALL record the status cancelled and filled 6, and flag the record as fill drift

#### Scenario: Run books an order that filled while it waited

- **WHEN** a close sends a sell of 1.221186 shares that the broker reports pending at submission and filled 1.221186 while the run waits, and the run books it
- **THEN** the order record SHALL show the status filled, filled 1.221186 and the fill price, SHALL be settled, and SHALL NOT be flagged as fill drift

#### Scenario: Booking without the broker's fill

- **WHEN** an order is marked booked without the broker's filled quantity
- **THEN** the record SHALL stay unsettled, and the next reconciliation pass SHALL settle it from the broker

#### Scenario: True drift still flagged

- **WHEN** a run books 10 shares of an order whose final fill the broker reports as 6
- **THEN** the record SHALL be flagged as fill drift

#### Scenario: Stale records are repaired

- **WHEN** a booked, settled record of a bot or AI portfolio still shows a non-final broker status such as pending
- **THEN** it SHALL be returned to the settle pass, SHALL no longer be flagged as fill drift meanwhile, and the next reconciliation pass SHALL record its final status and fill

#### Scenario: Settling changes no ledger

- **WHEN** a record is settled
- **THEN** no AI-portfolio ledger, bot position, trade or cash SHALL change

#### Scenario: Order still working

- **WHEN** a booked order is still open at the broker during a reconciliation pass
- **THEN** it SHALL stay unsettled for a later pass

#### Scenario: Broker lookup fails for one record

- **WHEN** looking up one booked record fails
- **THEN** the other records SHALL still be settled and the reconciliation SHALL complete
