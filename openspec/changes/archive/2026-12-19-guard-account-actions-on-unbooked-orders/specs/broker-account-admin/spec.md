## ADDED Requirements

### Requirement: Unbooked orders block account fix actions

The positions comparison SHALL mark a row as awaiting booking when the account holder has a journaled order for that symbol that is not yet booked or closed out. The symbol is matched by the order's ticker or broker symbol. A row awaiting booking SHALL NOT be flattenable, restorable or eligible for a fee write-off, whatever its classification. The flatten, restore and write-off actions SHALL recompute this at execution and skip such a symbol with the reason `awaiting_booking`, both when the symbol is requested on its own and when acting on all eligible symbols. Rows without an unresolved order SHALL be unaffected.

#### Scenario: Filled but unbooked sell does not offer a restore

- **WHEN** a portfolio's close sell has filled at the broker but its journaled order is still unbooked, so the account holds less of the symbol than Cadence tracks
- **THEN** the symbol's row SHALL be marked awaiting booking
- **AND** it SHALL NOT be restorable

#### Scenario: Unbooked buy does not offer a flatten

- **WHEN** an order to buy a symbol has filled at the broker but is still unbooked, so the account holds more than Cadence tracks
- **THEN** the symbol's row SHALL be marked awaiting booking and SHALL NOT be flattenable

#### Scenario: Restore skips a symbol awaiting booking

- **WHEN** the operator requests a restore, for that symbol or for all symbols, while the symbol has an unresolved journaled order
- **THEN** no order SHALL be sent for that symbol
- **AND** it SHALL be reported as skipped with the reason `awaiting_booking`

#### Scenario: Write-off skips a symbol awaiting booking

- **WHEN** a crypto symbol whose difference is within the fee tolerance has an unresolved journaled order
- **THEN** the row SHALL NOT be eligible for a write-off
- **AND** a requested write-off of it SHALL leave every ledger unchanged and report it as skipped

#### Scenario: Another user's unbooked order does not block

- **WHEN** only another user's account has an unresolved journaled order for the symbol
- **THEN** the caller's row for that symbol SHALL NOT be marked awaiting booking

#### Scenario: Booking clears the block

- **WHEN** reconciliation books the order
- **THEN** the row SHALL no longer be marked awaiting booking
- **AND** it SHALL be classified and offered fix actions as before
