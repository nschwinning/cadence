## MODIFIED Requirements

### Requirement: Dashboard broker account tile

The dashboard SHALL show a "Broker account" section containing a tile with the signed-in user's broker account's **free capital** — the capital still usable for new bots and AI portfolios. Free capital is the lower of:

- (a) the account's cash excluding short-sale proceeds, minus the cash Cadence has committed (the committed-cash check's difference);
- (b) the account's buying power, taken as the lower of its cash buying power and its margin buying power as reported by the broker. Cadence never borrows, and the broker rejects any buy beyond its buying power regardless of cash.

The tile SHALL also show the committed total, the account cash and the buying power it is measured against, in the app's USD formatting, and SHALL link to the Account page. The tile SHALL be account-wide: it SHALL NOT react to the dashboard range selector or to the combined-equity chart's portfolio selection. It SHALL refresh periodically like the rest of the live dashboard figures.

The tile SHALL warn:

- with an amber "low capital" warning when free capital is positive but below $1,000, the smallest capital a new bot or AI portfolio can be built with;
- with a red "no buying power" warning when that buying power (the lower of cash and margin buying power) is zero or negative, stating that the broker rejects every buy until margin is freed (for example by covering short positions);
- with a red "no capital left" warning when free capital is zero or negative while buying power remains, stating that new bots or portfolios cannot be funded;
- with a red "short positions" warning when the account holds one or more short positions, stating how many and their total value.

The short-positions warning SHALL be shown together with whichever capital warning applies. When none applies the tile SHALL show no warning. When the broker account cannot be read the tile SHALL say the broker is unavailable instead of showing figures or warnings.

#### Scenario: Healthy account

- **WHEN** free capital is $25,000 and the account holds no short positions
- **THEN** the tile SHALL show $25,000 of free capital, the committed total, account cash and buying power, and no warning

#### Scenario: Low capital

- **WHEN** free capital is $600
- **THEN** the tile SHALL show an amber low-capital warning

#### Scenario: No capital left

- **WHEN** free capital is zero or negative while the account still has buying power
- **THEN** the tile SHALL show a red warning that no capital is left for new bots or portfolios

#### Scenario: Buying power caps free capital

- **WHEN** Cadence's cash arithmetic leaves $25,000 free but the account's buying power is $8,000
- **THEN** the tile SHALL show $8,000 of free capital

#### Scenario: No buying power

- **WHEN** the account's buying power is $0 while short positions tie up its margin
- **THEN** the tile SHALL show $0 of free capital and a red "no buying power" warning together with the short-positions warning, and no "no capital left" warning

#### Scenario: Short positions

- **WHEN** the account holds two short positions worth $201,000 in total
- **THEN** the tile SHALL show a red warning naming two short positions and $201,000

#### Scenario: Broker unavailable

- **WHEN** the broker account cannot be read
- **THEN** the tile SHALL say the broker is unavailable and show no figures or warnings

#### Scenario: Independent of range and selection

- **WHEN** the operator changes the dashboard range or deselects portfolios in the equity chart
- **THEN** the tile's figures SHALL NOT change

#### Scenario: Margin buying power does not inflate free capital

- **WHEN** Cadence's arithmetic leaves $40,000 free, cash buying power is $30,000 and margin buying power is $325,000
- **THEN** the tile SHALL show $30,000 of free capital

#### Scenario: Non-admin user sees their own account

- **WHEN** a trader who is not an administrator opens the dashboard
- **THEN** the tile SHALL show the figures of that trader's own account and link to the Account page

### Requirement: Dashboard health section

The dashboard SHALL show a "Health" section, alongside the Broker account tile, that surfaces everything needing the user's attention without opening bot details or the Account page:

- **Bot ticks**:
  - the time of the latest tick and its processed / failed counts;
  - a red warning when ticks are stale (the market is open and no tick has run for more than 15 minutes);
  - a red warning when the latest tick itself failed, with its error;
  - a list of failing bots, each with its display name linking to the bot, its consecutive failure count and error message.
- **Rebalance failures**: a list of portfolios whose latest rebalance failed, each with its name linking to the portfolio, its model and the failure error.
- **Retired models**: a list of portfolios still on a retired model, each linking to the portfolio, with a "Migrate to…" action that lets the user pick a non-retired model and move all portfolios on that retired model in one step, then refreshes the dashboard.
- **Account consistency**: counts of orphan positions, shortfalls, short positions and unresolved orders from the user's own broker account overview, each non-zero count highlighted and the line linking to the Account page. When all are zero, it SHALL say the account matches Cadence's records. When the broker account cannot be read, this line SHALL say so.

When nothing needs attention the section SHALL state that all is healthy. The section SHALL be independent of the dashboard range and the equity-chart selection.

#### Scenario: All healthy

- **WHEN** ticks are current, no bot is failing, no rebalance failed, no portfolio uses a retired model and the account matches Cadence's records
- **THEN** the section SHALL show the latest tick and state that everything is healthy

#### Scenario: Stale ticks

- **WHEN** the overview reports ticks as stale
- **THEN** the section SHALL show a red warning that bot ticks have stopped running

#### Scenario: Failing bot is surfaced

- **WHEN** a bot has failed its last two ticks with a broker rejection
- **THEN** the section SHALL list it with a link to the bot, two consecutive failures and the rejection message

#### Scenario: Inconsistencies are counted

- **WHEN** the account has two short positions and one unresolved order
- **THEN** the section SHALL highlight two shorts and one unresolved order and link to the Account page

#### Scenario: Failed rebalance is surfaced

- **WHEN** a portfolio's latest rebalance failed because the provider rejected its model
- **THEN** the section SHALL list the portfolio with its model and that error, and SHALL NOT state that everything is healthy

#### Scenario: Retired-model portfolios can be migrated

- **WHEN** two portfolios use a retired model and the user picks a non-retired model under "Migrate to…" and confirms
- **THEN** the UI SHALL request the migration, refresh the dashboard, and no longer list those portfolios as retired

## ADDED Requirements

### Requirement: Account navigation entry and page

The application shell SHALL provide an "Account" navigation entry for every signed-in user, placed directly after the "System" entry, leading to an Account page about the user's own brokerage account. The entry SHALL indicate when it is the active view, like the other navigation entries. The System page SHALL remain unchanged.

The Account page SHALL show the broker account overview:

- account cash, cash buying power, margin buying power and total value;
- the committed-cash check, with its itemised contributors, committed total, account cash (excluding short-sale proceeds, with the excluded amount shown) and difference, visibly warning on a shortfall;
- the open orders;
- the unresolved orders, with a "Reconcile now" action that shows the reconciliation result;
- the positions comparison, with each row's broker quantity, Cadence quantity, classification and orphan quantity;
- an orders log.

The page SHALL offer a manual refresh. When the broker is unavailable, the page SHALL say so instead of showing figures.

Each orphan, shortfall or short row SHALL show its likely source and any open assignment. It SHALL offer a "Details" control that opens the row's full attribution (the evidence items with their time, owner, description and effect, and the likely source) and the symbol's assignment history. When the user has the trader role, it SHALL also offer an "Assign" control. This control lets the user pick one of their own portfolios or bots, or "outside Cadence", and enter an optional note; once confirmed, the row SHALL show the assignment. An open assignment SHALL offer "Clear".

The orders log SHALL list the account's journaled orders, paginated with Prev/Next and "Page X of N". Each entry SHALL show its owner (linking to the portfolio or bot), symbol, side, requested, filled and booked quantity, fill price, broker status, state and fill-drift flag. The log SHALL offer filters for owner, symbol, state and fill drift only.

Fix actions:

- **Flatten.** Each flattenable orphan row SHALL offer a "Flatten" action. The page SHALL offer a "Flatten all orphans" action when at least one row is flattenable.
- **Restore.** Each shortfall or short row without a pending order SHALL offer a "Restore" action showing the quantity that would be bought. The page SHALL offer a "Restore all" action when at least one row is restorable.
- **Write off.** Each crypto row eligible for a fee write-off SHALL offer a "Write off" action showing the quantity that would be removed from Cadence's records. The page SHALL offer "Write off all" when at least one row is eligible.

Each Flatten and Restore action SHALL first open a confirmation dialog naming the symbols and quantities that will be sold or bought, and noting that the final quantities are recomputed at execution. Each Write off action SHALL first open a confirmation dialog stating that Cadence's records are lowered to the account's holding and no order is sent. Nothing SHALL be sold, bought or written off unless the user confirms.

The fix, reconcile and assign actions SHALL be offered only to users with the trader role. After an action completes, the page SHALL show the per-symbol outcome and refresh the overview. Rows that are neither flattenable nor restorable SHALL show why (matched or pending order) and offer no fix action.

#### Scenario: Account entry follows System

- **WHEN** a signed-in user views the sidebar navigation
- **THEN** it SHALL show an "Account" entry directly after the "System" entry

#### Scenario: Account page shows the account and cash check

- **WHEN** the user opens the Account page and the broker is reachable
- **THEN** the page SHALL show the account's cash, buying power and total value, the cash check with its contributors and difference, the open orders, and the positions comparison

#### Scenario: Shortfall is highlighted

- **WHEN** the cash check reports a shortfall
- **THEN** the page SHALL visibly warn that Cadence has committed more cash than the account holds

#### Scenario: Flatten requires confirmation

- **WHEN** the user selects "Flatten" on an orphan row
- **THEN** the page SHALL show a confirmation dialog naming the symbol and orphan quantity, and SHALL submit nothing if the user cancels

#### Scenario: Outcome is shown after flattening

- **WHEN** the user confirms a flatten action
- **THEN** the page SHALL show each symbol's outcome (sold, skipped or failed with its reason) and refresh the overview

#### Scenario: Non-flattenable rows explain themselves

- **WHEN** a row is matched, a shortfall, short, or has a pending order
- **THEN** it SHALL show that status and offer no flatten action

#### Scenario: Broker unavailable on the Account page

- **WHEN** the broker cannot be reached
- **THEN** the Account page SHALL say the broker is unavailable and show no figures or actions

#### Scenario: Restore requires confirmation

- **WHEN** the user selects "Restore" on a short or shortfall row
- **THEN** the page SHALL show a confirmation dialog naming the symbol and the quantity to buy, and SHALL submit nothing if the user cancels

#### Scenario: Unresolved orders and reconcile now

- **WHEN** the overview lists unresolved orders and the user selects "Reconcile now"
- **THEN** the page SHALL run reconciliation, show the booked, closed-out and remaining counts, and refresh the overview

#### Scenario: Write off requires confirmation

- **WHEN** the user selects "Write off" on an eligible crypto row
- **THEN** the page SHALL show a confirmation naming the coin and quantity, stating that no order is sent, and SHALL change nothing if the user cancels

#### Scenario: Attribution details

- **WHEN** the user opens "Details" on a shortfall row
- **THEN** the page SHALL load and show the row's evidence items with their effects, the likely source and the assignment history

#### Scenario: Assign a discrepancy

- **WHEN** a trader selects "Assign" on an orphan row, picks one of their bots, enters a note and confirms
- **THEN** the page SHALL record the assignment and show the bot and note on the row

#### Scenario: Viewer sees no actions

- **WHEN** a user with only the viewer role opens the Account page
- **THEN** the page SHALL show the overview, attribution and orders log, and SHALL offer no Flatten, Restore, Write off, Reconcile now or Assign action

#### Scenario: Orders log filter

- **WHEN** the user filters the orders log for fill drift
- **THEN** only orders flagged with fill drift SHALL be listed

### Requirement: Admin page holds platform settings

The application shell SHALL keep an "Admin" navigation entry, visible to administrators only, placed directly after the "Account" entry. It SHALL lead to an Admin page that holds platform-wide settings only: the recommender model card and the platform credentials. The Admin page SHALL NOT show any brokerage account figures, positions, orders or account actions; those live on the Account page.

#### Scenario: Admin entry follows Account

- **WHEN** an administrator views the sidebar navigation
- **THEN** it SHALL show an "Admin" entry directly after the "Account" entry

#### Scenario: Admin page has no account section

- **WHEN** an administrator opens the Admin page
- **THEN** it SHALL show the platform settings and no broker account overview or account actions

### Requirement: Orders panel on portfolio and bot detail

The AI portfolio detail page and the strategy bot detail page SHALL each show an "Orders" panel listing that portfolio's or bot's journaled orders, newest first. The list SHALL be paginated with Prev/Next and "Page X of N". Each entry SHALL show:

- the submission time (in the viewer's local time), symbol, side and purpose;
- the requested, filled and booked quantity, and the fill price;
- the broker status and the state (pending, booked or closed out).

Entries with fill drift SHALL be visibly flagged, with the difference stated in text and not by colour alone. With no orders, the panel SHALL say so. The panel SHALL be read-only.

#### Scenario: Bot detail shows its orders

- **WHEN** a user opens a bot that has sent orders
- **THEN** the Orders panel SHALL list them with quantities, price, status and state

#### Scenario: Drift is flagged

- **WHEN** a portfolio order was booked as 10 but filled 6
- **THEN** its entry SHALL be flagged and state the 4-share difference

#### Scenario: Paging

- **WHEN** a portfolio has 45 orders and the user selects Next
- **THEN** the panel SHALL show the next page and "Page 2 of 3"

#### Scenario: No orders

- **WHEN** a new portfolio has sent no orders
- **THEN** the panel SHALL say there are no orders yet

## REMOVED Requirements

### Requirement: Admin navigation entry and page

**Reason**: The brokerage account overview and its actions are per user now and move to the new Account page, open to every signed-in user (see "Account navigation entry and page"). The Admin page keeps only platform settings (see "Admin page holds platform settings").

**Migration**: Use the Account page (`/account`) for the account overview, positions, orders and the Flatten / Restore / Write off / Reconcile actions. API clients move from `/api/v1/admin/account` and the `/api/v1/admin` action endpoints to `/api/v1/account`.
