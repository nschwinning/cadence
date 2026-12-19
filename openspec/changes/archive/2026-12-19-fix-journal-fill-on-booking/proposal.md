## Why

When an AI portfolio run (build, rebalance, close, stop-loss, scope change) or a strategy bot books an order that filled while the run was waiting for it, the order record is marked booked and — because the broker status is final — settled at once, but the broker's final status, filled quantity and fill price are never written onto it. The record keeps what the broker answered at submission (e.g. `pending`, filled 0). The orders log then shows a false **fill drift** ("booked 1.22, filled 0"), the settle pass never revisits the record (it is already settled), and the Account page's likely-source evidence counts the false drift. A user saw exactly this on a TMO close sell that had actually filled and been booked correctly.

## What Changes

- Marking an order booked records the broker's final status, filled quantity and average fill price on the record whenever the booking caller has them (every run-path booking and reconciliation does).
- A record is settled at booking only when the status is final **and** the fill was supplied; otherwise it is left for the settle pass.
- A data-repair migration un-settles existing booked records whose stored broker status is not final (the stale submission answer), so the next reconciliation pass settles them with the real fill and their false drift disappears.
- Ledgers, booked quantities and the drift rule itself are unchanged; true drift (a partial fill or over-booking) is still flagged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `order-journal`: "Settle booked orders" — booking with a final status records the final fill on the record; stale records are re-settled.

## Impact

- Backend: `orders/journal.py` (`mark_booked`), `orders/reconcile.py`, `paper_trading/service.py` (`book_fill` and its scope-change caller), `ai_portfolio/_helpers.py`, `ai_portfolio/stop_loss.py`, `strategy_bots/engine.py`.
- Migration: data-only repair of `broker_orders.settled_at`; no schema change.
- No API or frontend change.
