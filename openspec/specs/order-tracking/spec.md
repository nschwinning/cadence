# order-tracking Specification

## Purpose

Show every order Cadence sent on a user's brokerage account per AI portfolio and strategy bot, and explain where each orphan position, shortfall and short comes from — automatically from the order journal and the broker's records, and by the user's own recorded assignment when the evidence is unclear.

## Requirements

### Requirement: Orders per portfolio and bot

The system SHALL list the journaled orders of one AI portfolio or one strategy bot, newest first and paginated (a page size defaulting to 20, at most 100, and an offset, with the total count). Each entry SHALL carry:

- its submission time, symbol, side and purpose;
- the requested quantity, the filled quantity, the quantity booked into the owner's ledger, and the average fill price;
- the broker status, and the journal state shown as pending, booked or closed out;
- a **fill drift** flag when the booked quantity differs from the final filled quantity.

Only the owner's own user SHALL be able to read the list, and reading it SHALL NOT change anything.

#### Scenario: Portfolio orders are listed

- **WHEN** a user opens the orders of their AI portfolio that sent 25 orders
- **THEN** the first page SHALL show the 20 newest with their quantities, price, status and state, and report a total of 25

#### Scenario: Partly filled order shows drift

- **WHEN** a portfolio's buy of 10 shares was booked as 10 but finally filled 6
- **THEN** its entry SHALL show requested 10, filled 6, booked 10 and a fill-drift flag

#### Scenario: Unbooked order is pending

- **WHEN** a bot's order has been submitted but not yet booked
- **THEN** its entry SHALL show the state pending and no booked quantity

#### Scenario: Another user's portfolio

- **WHEN** a user requests the orders of a portfolio they do not own
- **THEN** the request SHALL be refused as not found

#### Scenario: No orders yet

- **WHEN** a newly created bot has sent no orders
- **THEN** the list SHALL be empty with a total of 0

### Requirement: Account orders log

The system SHALL provide a log of every journaled order on the signed-in user's own brokerage account, newest first and paginated like the per-owner lists. Each entry SHALL carry the per-owner fields plus its owner, shown as the owning portfolio's or bot's name, or "Account correction" for Flatten and Restore orders. The log SHALL be filterable by:

- owner;
- symbol, in any spelling of it;
- journal state;
- fill drift only.

It SHALL NOT include another user's orders.

#### Scenario: Filter by symbol

- **WHEN** the user filters the log by "BTC/USD"
- **THEN** only orders for that coin SHALL be listed, whether journaled as "BTC/USD" or "BTCUSD"

#### Scenario: Drift only

- **WHEN** the user filters for fill drift
- **THEN** only orders whose booked quantity differs from their final fill SHALL be listed

#### Scenario: Corrective orders are labelled

- **WHEN** the log contains a Restore purchase
- **THEN** its owner SHALL read "Account correction"

### Requirement: Discrepancy attribution

For each symbol that the positions comparison classifies as orphan, shortfall or short, the system SHALL provide an attribution on request. The attribution lists evidence items. Each item SHALL state its kind, its time, its owner where known, a description, and its **effect**: how much it moved the broker's holding relative to Cadence's records (positive towards an orphan, negative towards a shortfall). The evidence kinds SHALL be:

- **Fill drift.** A journaled order whose final fill differs from what was booked. The effect is the unbooked part, signed by side.
- **Pending order.** A journaled order not yet booked or closed out, with a fill at the broker. The effect is its fill, signed by side.
- **Corrective order.** A Flatten or Restore order. The effect is its fill, signed by side.
- **Untracked broker order.** A filled broker order for the symbol that is not in Cadence's journal, within the attribution window and no earlier than the account's first journaled order. The effect is its fill, signed by side.
- **Corporate action.** A split, spin-off, merger, symbol change or reorganisation on the symbol reported by the broker within the attribution window. The effect is the quantity change it made.
- **Crypto fee residue.** For a crypto shortfall within the write-off tolerance, the part not explained by any other item.
- **Unexplained.** The difference between the discrepancy and the sum of all other effects, when it exceeds a small tolerance.

The attribution SHALL name a **likely source**: the owner, corporate action or "unexplained" whose combined effect in the discrepancy's direction is largest. When a broker lookup fails, the attribution SHALL still return the journal-based evidence and mark the broker-based evidence as unavailable. Computing an attribution SHALL NOT change any ledger, journal record or broker position.

#### Scenario: AI portfolio over-booked a buy

- **WHEN** the account holds 6 shares of a symbol, Cadence tracks 10, and the only portfolio holding it booked a buy of 10 that filled 6
- **THEN** the attribution SHALL list a fill-drift item of −4 owned by that portfolio and name it the likely source, with nothing unexplained

#### Scenario: Split explains an orphan

- **WHEN** the account holds 20 shares, Cadence tracks 10, and the broker reports a 2-for-1 split on the symbol within the window
- **THEN** the attribution SHALL list a corporate-action item of +10 and name the split the likely source

#### Scenario: Order placed outside Cadence

- **WHEN** the account holds 5 shares of a symbol Cadence never traded, and the broker shows a filled buy of 5 with no journal record
- **THEN** the attribution SHALL list an untracked-broker-order item of +5

#### Scenario: Nothing explains it

- **WHEN** no evidence accounts for a shortfall of 3
- **THEN** the attribution SHALL list an unexplained item of −3 and name "unexplained" the likely source

#### Scenario: Broker lookup fails

- **WHEN** the broker cannot list orders or activities while an attribution is requested
- **THEN** the journal-based items SHALL still be returned and the broker-based evidence SHALL be marked unavailable

### Requirement: Likely source in the positions comparison

Each orphan, shortfall or short row of the positions comparison SHALL show its likely source as far as the order journal alone can tell, together with its open manual assignment if there is one. Opening the full attribution SHALL be a separate request, so that loading the overview makes no per-symbol broker lookups.

#### Scenario: Journal explains the row

- **WHEN** a shortfall row is fully explained by one bot's fill drift
- **THEN** the row SHALL name that bot as its likely source without the full attribution being opened

#### Scenario: Row with an assignment

- **WHEN** a row has an open manual assignment to a portfolio
- **THEN** the row SHALL show that portfolio as assigned, with the note

### Requirement: Manual discrepancy assignment

A user with the trader role SHALL be able to assign a current orphan, shortfall or short of their own account to one of their own AI portfolios or strategy bots, or to "outside Cadence", with an optional note of at most 500 characters. The assignment SHALL record:

- the symbol and the discrepancy kind;
- the discrepancy quantity at the time;
- the owner and the note;
- who made it and when.

An assignment SHALL be a record only: it SHALL NOT change any ledger, journal record or position, and SHALL NOT send an order.

A symbol SHALL have at most one open assignment per discrepancy kind; a new assignment SHALL close the previous one. An open assignment SHALL be closed:

- when the user clears it;
- when a Flatten, Restore or Write off acts on the symbol;
- when the symbol is next found matched or of a different kind.

Closed assignments SHALL remain readable as the symbol's history. When the current discrepancy quantity differs from the assigned quantity, the assignment SHALL be shown as having changed since it was made.

#### Scenario: Assign a shortfall to a bot

- **WHEN** a trader assigns a NVDA shortfall of 2 to one of their bots with the note "late fill before restart"
- **THEN** the NVDA row SHALL show that bot as assigned with the note, and no ledger or order SHALL change

#### Scenario: Assigning to someone else's bot is refused

- **WHEN** a user assigns a discrepancy to a bot that belongs to another user
- **THEN** the request SHALL be refused and nothing recorded

#### Scenario: Viewer cannot assign

- **WHEN** a user with only the viewer role tries to assign a discrepancy
- **THEN** the request SHALL be refused as forbidden

#### Scenario: Fix closes the assignment

- **WHEN** the user restores a shortfall that had an open assignment
- **THEN** the assignment SHALL be closed and remain in the symbol's history

#### Scenario: Quantity changed since assignment

- **WHEN** an orphan was assigned at 5 and is now 8
- **THEN** the assignment SHALL be shown with its original 5 and marked as changed

#### Scenario: Resolved symbol closes its assignment

- **WHEN** a symbol with an open assignment is matched the next time the account is viewed
- **THEN** the assignment SHALL be closed
