## ADDED Requirements

### Requirement: AI-portfolio runs book only broker-confirmed fills

An AI-portfolio run — rebalance, close, stop-loss or scope-change liquidation — SHALL wait, bounded by the configured fill-wait timeout, for the orders it submitted to reach a final state at the broker, and SHALL then book into the portfolio only the orders the broker reports as **filled**, at the **filled quantity** and fill price the broker reports. An order that is still working, partly filled, or that the broker no longer reports when the wait ends SHALL NOT be booked by the run; its order record SHALL stay unbooked so that reconciliation books the actual fill exactly once when the order is final. Such an order SHALL still be reported on the run as sent, with its last known broker status.

Before a rebalance trades, the system SHALL determine which tickers the portfolio still has an unbooked, unresolved order for. It SHALL NOT submit an order for such a ticker in that run. It SHALL hold the ticker's weight — its target weight or its current holding, whichever is larger — as cash rather than redeploy it, and SHALL report the ticker as not executed because an earlier order is still open. The stop-loss scan SHALL likewise leave a position alone while the portfolio has an unbooked, unresolved order for it.

A stop-loss sell that is sent but not filled within the wait SHALL still record the stop-loss run and the ticker's quarantine. Its sale and realised profit/loss SHALL be booked by reconciliation once it fills. With an immediate-fill broker every order SHALL be filled and booked within the same run, exactly as before.

#### Scenario: Partial fill is booked at the filled quantity

- **WHEN** an AI rebalance buys 10 shares and the broker reports the order filled with 6 shares
- **THEN** the portfolio SHALL book 6 shares at the filled price, and its order record's booked quantity SHALL equal the filled quantity

#### Scenario: Order still working after the wait is left to reconciliation

- **WHEN** an AI-portfolio order is still working at the broker when the fill wait ends
- **THEN** the run SHALL NOT book it and SHALL report it as sent with its working status, and a later reconciliation SHALL book its actual fill once the order is final

#### Scenario: Ticker with an open order is not traded again

- **WHEN** a rebalance runs while the portfolio still has an unbooked, unresolved order for a ticker
- **THEN** no order SHALL be sent for that ticker in that run, its weight SHALL be held as cash, and it SHALL be reported as not executed because an earlier order is still open

#### Scenario: Pending stop-loss exit is not sent twice

- **WHEN** a stop-loss sell was sent but has not filled, and the next stop-loss scan finds the position still below its trigger
- **THEN** no second sell SHALL be sent for that position

#### Scenario: Unfilled stop-loss still quarantines the ticker

- **WHEN** a stop-loss sell is sent but has not filled when the wait ends
- **THEN** the stop-loss run and the ticker's quarantine SHALL be recorded, and the sale SHALL be booked by reconciliation once it fills

#### Scenario: Immediate-fill broker is unchanged

- **WHEN** the broker fills every order immediately (the offline stub)
- **THEN** every submitted order SHALL be booked within the same run at its filled quantity

## MODIFIED Requirements

### Requirement: Scheduled reconciliation of all sessions' open orders

The system SHALL provide a scheduled entry point that reconciles the non-terminal
orders of every paper-trading session, so that order state and cost basis resolve
even when no client is viewing a session. This entry point SHALL be protected by the
same cron authorization used by other scheduled operations and SHALL reject requests
lacking a valid cron token. It SHALL also resolve, for each brokerage account, the
AI-portfolio order records that are not yet booked, booking each final fill into its
portfolio exactly once, so an order a run left unbooked is booked even when no later
run trades that portfolio. A failure to reconcile one session or account SHALL NOT
prevent the remaining ones from being reconciled. The operation SHALL report how many
sessions and trades were reconciled and how many order records were booked.

#### Scenario: Cron reconciles open orders across sessions

- **WHEN** the scheduled reconciliation entry point is invoked with a valid cron token
- **THEN** the system SHALL reconcile the non-terminal orders of all sessions and
  SHALL report the sessions and trades it reconciled

#### Scenario: Cron request without a valid token is rejected

- **WHEN** the scheduled reconciliation entry point is invoked without a valid cron
  token
- **THEN** the system SHALL reject the request and SHALL NOT reconcile any session

#### Scenario: One session's failure does not stop the rest

- **WHEN** reconciling one session fails during a scheduled run
- **THEN** the system SHALL continue reconciling the remaining sessions

#### Scenario: Deferred AI fill is booked by the scheduled reconciliation

- **WHEN** an AI-portfolio order a run left unbooked has since filled, and the scheduled reconciliation runs
- **THEN** the fill SHALL be booked into that portfolio exactly once and counted as a booked order record
