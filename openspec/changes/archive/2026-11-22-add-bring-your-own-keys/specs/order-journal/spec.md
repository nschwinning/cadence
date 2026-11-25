## ADDED Requirements

### Requirement: Reconcile on the order's own account

Every order record SHALL carry the brokerage account it was placed on (its owner's). The record
SHALL be looked up, and any cancellation or fill resolved, with that account's keys. A
reconciliation pass started for one user or job SHALL resolve only the records of the accounts
it covers. When an account's keys are missing or rejected, that account's records SHALL stay
unresolved for a later pass, and the records of other accounts SHALL still be resolved.

#### Scenario: Orders on two accounts

- **WHEN** Alice and Bob each have an unbooked filled order and reconciliation runs for both
- **THEN** Alice's order SHALL be looked up with Alice's keys and Bob's with Bob's, and each
  SHALL be booked into its owner's bot or portfolio

#### Scenario: Keys removed meanwhile

- **WHEN** an account's keys cannot be used during reconciliation
- **THEN** that account's unbooked records SHALL remain unbooked, and the pass SHALL continue with
  the other accounts
