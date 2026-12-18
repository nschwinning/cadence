## MODIFIED Requirements

### Requirement: Positions comparison with orphan detection

The account overview SHALL compare, per symbol, the quantity the broker account holds against the quantity Cadence tracks.

The Cadence-tracked quantity SHALL be the sum of:

- the signed-in user's own AI portfolios' open ledger positions, regardless of the portfolio's status;
- the user's own strategy bots' open positions, regardless of the bot's status, so stopped bots not yet flattened still count.

Other users' holdings live in their own broker accounts and SHALL NOT count. Symbols SHALL be matched in the broker's symbol format, so that, for example, a class share or a crypto pair held under different spellings is treated as one symbol. Each row SHALL carry the broker quantity, the Cadence quantity, and a classification:

- **matched** — the quantities agree within a small tolerance;
- **orphan** — the broker holds more than Cadence tracks; the **orphan quantity** is the excess (broker − Cadence);
- **shortfall** — Cadence tracks more than the broker holds;
- **short** — the broker holds a negative quantity.

A row whose symbol has an open order SHALL be marked as having a pending order. Only orphan rows without a pending order SHALL be flattenable.

#### Scenario: Symbol owned entirely outside Cadence

- **WHEN** the broker holds 10 shares of a symbol Cadence does not track at all
- **THEN** the row SHALL be classified orphan with an orphan quantity of 10

#### Scenario: Symbol shared with Cadence

- **WHEN** the broker holds 15 shares of a symbol and Cadence sessions and bots together track 10
- **THEN** the row SHALL be classified orphan with an orphan quantity of 5

#### Scenario: Stopped bot positions still count as Cadence's

- **WHEN** a stopped bot still holds 4 shares of a symbol awaiting flattening and the broker holds 4 shares
- **THEN** the row SHALL be classified matched, not orphan

#### Scenario: Cadence tracks more than the account holds

- **WHEN** Cadence tracks 10 shares of a symbol but the broker holds 6
- **THEN** the row SHALL be classified shortfall and SHALL NOT be flattenable

#### Scenario: Symbol with a pending order is not flattenable

- **WHEN** an orphan row's symbol has an open order in the account
- **THEN** the row SHALL be marked as having a pending order and SHALL NOT be flattenable

#### Scenario: Other users' holdings do not count

- **WHEN** another user's bot holds 5 shares of a symbol and the signed-in user's account holds 5 shares of it that none of the user's own sessions or bots track
- **THEN** the row SHALL be classified orphan with an orphan quantity of 5

## ADDED Requirements

### Requirement: Each user's own brokerage account

The account overview, committed-cash check, open orders, positions comparison, unresolved orders, orders log, discrepancy attribution, and the flatten, restore, reconcile and write-off actions SHALL be available to every signed-in user. Each user's view SHALL work on that user's own Alpaca account, using the user's own keys and the user's own Cadence sessions, bots and orchestrators.

- Reading SHALL need only the viewer role.
- Flatten, restore, write-off, reconcile and assignment actions SHALL need the trader role.
- Neither SHALL need the administrator role.
- A user without Alpaca keys SHALL see the broker reported as unavailable with the reason "missing Alpaca keys".
- No request SHALL read or trade another user's brokerage account.

#### Scenario: Trader flattens on their own account

- **WHEN** a trader flattens an orphan position
- **THEN** the sell order SHALL be placed with the trader's own Alpaca keys and recorded against the trader's account

#### Scenario: Viewer sees but cannot act

- **WHEN** a user with only the viewer role opens their account overview and then requests a flatten
- **THEN** the overview SHALL be returned and the flatten SHALL be refused as forbidden

#### Scenario: User without keys

- **WHEN** a user without Alpaca keys opens their account overview
- **THEN** the broker SHALL be reported as unavailable with the reason "missing Alpaca keys"

#### Scenario: Two users see separate accounts

- **WHEN** two users with their own Alpaca keys each open their account overview
- **THEN** each SHALL see only their own account's figures, positions and orders

## REMOVED Requirements

### Requirement: The admin's own brokerage account

**Reason**: The account overview and its actions are no longer admin-only; every signed-in user gets them on their own account (see "Each user's own brokerage account").

**Migration**: Admins keep the same behaviour on their own account, now under `/api/v1/account` and the Account page; the `/api/v1/admin` account endpoints are removed.
