# broker-account-admin Specification

## Purpose

Give the operator a live view of the shared broker account that every Cadence AI portfolio,
strategy bot and bot orchestrator trades in, reconcile it against what Cadence believes it holds
and has committed, and let the operator sell positions that no Cadence session owns.

## Requirements

### Requirement: Broker account overview

The system SHALL provide a read-only account overview, fetched live from the broker on each
request, containing the account's cash, its **cash buying power** (what can be bought without
margin, as the broker reports it), its **margin buying power**, and its total portfolio value. Every monetary
figure SHALL be in the account currency. When the broker cannot be reached or rejects the
request, the overview SHALL report the broker as unavailable with a non-secret reason rather
than failing silently or returning stale figures; no API key or secret SHALL ever be included
in the response.

#### Scenario: Overview shows live account figures

- **WHEN** the operator requests the account overview and the broker is reachable
- **THEN** the response SHALL include the account's current cash, buying power and total
  portfolio value as reported by the broker

#### Scenario: Broker unavailable

- **WHEN** the operator requests the account overview and the broker cannot be reached
- **THEN** the response SHALL mark the broker as unavailable with a non-secret reason and
  SHALL contain no account figures, positions or orders

#### Scenario: Cash and margin buying power are reported separately

- **WHEN** the broker reports $57,899 of cash buying power and $325,946 of margin buying power
- **THEN** the overview SHALL report both figures, labelled as cash and margin buying power

### Requirement: Committed-cash check

The account overview SHALL include a cash check comparing the cash Cadence believes is
committed against the account's cash. Committed cash SHALL be the sum of: each active AI
portfolio's cash (its allocated capital plus realised profit/loss, minus fees, minus the cost
basis of its open ledger positions); each active strategy bot's cash; each active bot
orchestrator's free capital; and the cash of each stopped orchestrator-deployed bot whose cash
has not yet been returned to its orchestrator; stopped manually created bots SHALL NOT count.
The account's cash used for the comparison SHALL exclude the proceeds of short sales (the
account's reported cash minus the absolute market value of its short positions), so short
positions never make the account appear to hold more free cash than it does; the overview SHALL
also show the reported cash and the short-sale proceeds it excludes.
The check SHALL list each contributor with its
name, kind and amount, the committed total, the account's cash, and the difference (account
cash minus committed total). When the difference is negative the check SHALL be flagged as a
shortfall. Computing the check SHALL NOT change any session, bot or orchestrator.

#### Scenario: Account covers Cadence's commitments

- **WHEN** the account's cash is at least the committed total
- **THEN** the check SHALL report a non-negative difference and no shortfall

#### Scenario: Cadence has committed more cash than the account holds

- **WHEN** the committed total exceeds the account's cash
- **THEN** the check SHALL report the negative difference and flag a shortfall

#### Scenario: Contributors are itemised

- **WHEN** the operator views the cash check
- **THEN** each active AI portfolio, active bot, active orchestrator and unreturned stopped
  orchestrator bot SHALL appear as its own line with its name, kind and cash amount

#### Scenario: Short-sale proceeds are excluded

- **WHEN** the account reports $294,000 cash while holding short positions worth $201,000
- **THEN** the check SHALL compare against $93,000 of cash and show the $201,000 excluded

### Requirement: Open orders listing

The account overview SHALL list the account's open orders with, for each, its symbol, side,
quantity, order type, status and submission time.

#### Scenario: Open orders are listed

- **WHEN** the account has open orders
- **THEN** the overview SHALL list each with its symbol, side, quantity, type, status and
  submission time

#### Scenario: No open orders

- **WHEN** the account has no open orders
- **THEN** the overview SHALL return an empty open-orders list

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

### Requirement: Flatten orphan positions

The system SHALL provide an action that sells orphan quantities, either for one requested
symbol or for all flattenable orphan rows. At execution time the system SHALL recompute the
positions comparison from live broker data and current Cadence records, and SHALL act only on
the recomputed orphan quantities — it SHALL NOT accept or use a quantity supplied by the
caller. For each symbol it SHALL submit a market sell of exactly the recomputed orphan
quantity, so Cadence-tracked quantity is never sold. It SHALL skip, with a reason, any symbol
that is no longer an orphan, has an open order, is a shortfall or short position, or is an
equity while the equity market is closed (crypto orphans MAY be sold at any time). A broker
rejection for one symbol SHALL be reported for that symbol and SHALL NOT prevent the other
symbols from being processed. Orphan sells SHALL NOT be recorded in any AI-portfolio ledger,
bot ledger, trade history or orchestrator pool. The response SHALL report, per symbol, the
outcome (sold with quantity and order id, skipped with reason, or failed with the broker's
reason).

#### Scenario: Flatten a single orphan

- **WHEN** the operator flattens a symbol whose recomputed orphan quantity is 5 while the
  market is open
- **THEN** the system SHALL submit a market sell for 5 of that symbol and report it as sold

#### Scenario: Caller quantities are ignored

- **WHEN** a flatten request is made for a symbol whose orphan quantity has changed since the
  page was loaded
- **THEN** the system SHALL sell only the freshly recomputed orphan quantity

#### Scenario: Symbol no longer orphaned

- **WHEN** the operator flattens a symbol that is now matched
- **THEN** the system SHALL submit no order and report it as skipped

#### Scenario: Equity orphan while the market is closed

- **WHEN** the operator flattens an equity orphan while the equity market is closed
- **THEN** the system SHALL submit no order and report it as skipped because the market is
  closed

#### Scenario: Flatten all continues past a rejection

- **WHEN** the operator flattens all orphans and the broker rejects the sell for one symbol
- **THEN** that symbol SHALL be reported as failed with the broker's reason and every other
  flattenable orphan SHALL still be processed

#### Scenario: Orphan sells leave Cadence's books untouched

- **WHEN** an orphan quantity is sold
- **THEN** no AI-portfolio ledger, bot position, trade history or orchestrator capital SHALL
  change

### Requirement: Restore Cadence-tracked positions

The system SHALL provide an action that buys back, for one requested symbol or for every eligible
symbol, the quantity by which the account holds less than Cadence tracks — a shortfall or a
short position — so that the account again holds exactly the quantity Cadence tracks. At
execution time the system SHALL recompute the positions comparison from live broker data and
current Cadence records and SHALL act only on the recomputed missing quantity; it SHALL NOT accept
a caller-supplied quantity. It SHALL skip, with a reason, any symbol that is no longer short of
Cadence's quantity, has an open order, or is an equity while the equity market is closed. A broker
rejection for one symbol SHALL be reported for that symbol and SHALL NOT prevent the others. Restore
purchases SHALL go through the order journal as administrator orders and SHALL NOT be booked into
any AI-portfolio ledger, bot ledger, trade history or orchestrator pool.

#### Scenario: Short position restored to Cadence's quantity

- **WHEN** Cadence tracks 4 shares of a symbol, the account is short 6, and the operator restores
  it while the market is open
- **THEN** the system SHALL buy 10 shares and report it as bought

#### Scenario: Shortfall restored

- **WHEN** Cadence tracks 10 shares and the account holds 6
- **THEN** a restore SHALL buy 4 shares

#### Scenario: Matched or orphan symbol is not restored

- **WHEN** a restore is requested for a symbol whose account quantity is at least Cadence's
- **THEN** no order SHALL be sent and it SHALL be reported as skipped

#### Scenario: Restore leaves Cadence's books untouched

- **WHEN** a restore purchase fills
- **THEN** no AI-portfolio ledger, bot position, trade history or orchestrator capital SHALL
  change

### Requirement: Unresolved orders view

The account overview SHALL list every journaled order that is not yet booked or closed out, with
its owner, symbol, side, quantity, status and age, and the system SHALL provide an on-demand
action that runs order reconciliation and reports how many records were booked, closed out, or
left unresolved.

#### Scenario: Unbooked order is listed

- **WHEN** a journaled order has not been booked or closed out
- **THEN** the overview SHALL list it with its owner, symbol, side, quantity, status and age

#### Scenario: Reconcile on demand

- **WHEN** the operator requests reconciliation
- **THEN** the system SHALL reconcile unresolved orders and report the booked, closed-out and
  remaining counts

### Requirement: Write off crypto fee differences

The system SHALL provide an action that, for one requested crypto symbol or for every eligible
one, lowers the AI portfolios' ledger quantities to the quantity the broker account holds when
Cadence tracks more of that coin than the account holds by no more than 1% of Cadence's quantity
(the residue of fees the broker charged in the coin). The reduction SHALL be split across the AI
portfolios holding the coin in proportion to their ledger quantities, SHALL keep each ledger's
average cost, and SHALL send no order. It SHALL be recomputed at execution from live data and
SHALL NOT accept a caller-supplied quantity. Symbols that are equities, have an open order, are
not a shortfall, or exceed the 1% tolerance SHALL be skipped with a reason. The positions
comparison SHALL mark eligible rows as write-off candidates with the quantity that would be
written off.

#### Scenario: Fee residue is written off

- **WHEN** two AI portfolios hold 600 and 400 ADA in their ledgers and the account holds 997.5
- **THEN** a write-off SHALL lower them to 598.5 and 399 ADA at unchanged average cost, and send
  no order

#### Scenario: Larger gaps are not written off

- **WHEN** Cadence tracks 10 SOL and the account holds 9.5
- **THEN** the write-off SHALL skip SOL as beyond the 1% tolerance

### Requirement: Broker minimum in administrator actions

Restore and Flatten SHALL skip a crypto order worth less than $10 (the broker's minimum crypto
order value), estimated from the position's current price, with the reason "below the $10
minimum", sending no order.

#### Scenario: Tiny crypto restore is skipped

- **WHEN** a restore would buy 0.0226 SOL worth about $3
- **THEN** no order SHALL be sent and SOL SHALL be reported as skipped below the $10 minimum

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
