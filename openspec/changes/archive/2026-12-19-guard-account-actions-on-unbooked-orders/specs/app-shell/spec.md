## ADDED Requirements

### Requirement: Account rows awaiting booking

On the Account page, a positions row marked as awaiting booking SHALL be labelled "awaiting booking — run Reconcile now". It SHALL offer no Flatten, Restore or Write off action, and it SHALL be left out of the "Flatten all orphans", "Restore all" and "Write off all" actions and their confirmation dialogs.

#### Scenario: Unbooked row explains itself

- **WHEN** a shortfall row is marked awaiting booking
- **THEN** the row SHALL show "awaiting booking — run Reconcile now"
- **AND** it SHALL offer no Restore action

#### Scenario: Bulk restore excludes rows awaiting booking

- **WHEN** the only shortfall rows are marked awaiting booking
- **THEN** the page SHALL NOT offer "Restore all"
