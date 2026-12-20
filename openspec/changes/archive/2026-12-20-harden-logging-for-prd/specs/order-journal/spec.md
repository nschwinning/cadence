## ADDED Requirements

### Requirement: Failed broker lookups leave records unresolved

Reconciliation and settling SHALL treat an order as missing at the broker only when the broker
explicitly reports that no such order exists. Any other failed lookup SHALL leave the record
unchanged for a later pass and SHALL be logged with the client order id and the cause. Examples
are rate limiting, a server error, an authentication error or a timeout. The same distinction
SHALL apply to looking up a position: only an explicit "no such position" means the account holds
none.

#### Scenario: Rate-limited lookup during reconciliation

- **WHEN** reconciliation looks up an expired record's order and the broker answers HTTP 429
- **THEN** the record SHALL stay unbooked and unresolved, a WARNING SHALL name its client order
  id, and the next pass SHALL look it up again

#### Scenario: Server error during settling

- **WHEN** settling looks up a booked record's order and the broker answers HTTP 500
- **THEN** the record SHALL stay unsettled and SHALL NOT be marked as not found

#### Scenario: Order genuinely unknown

- **WHEN** the broker answers that it has no order with the record's client order id
- **THEN** reconciliation SHALL close the record out without booking, as before
