## 1. Executor

- [x] 1.1 Add `filled_quantity` to `TradeResult`, set it from the broker order in `_submit_intent` and `execute_close`, and include it in `to_stats_dict`.
- [x] 1.2 Replace `_await_sell_fills` with `_await_fills(results) -> bool`. It refreshes status, filled quantity and fill price in place and is bounded by the existing fill-wait settings. Use it for the rebalance sells (still gating buys), for the rebalance buys, and once in `execute_close`.
- [x] 1.3 Add `booking_quantity(tr)`: return the filled quantity only for executed `FILLED` results, and `None` otherwise.
- [x] 1.4 Add a `blocked` parameter to `execute_rebalance`. A blocked ticker is skipped with "earlier order still open", and its weight (the larger of its target weight and its held weight) is held as cash.

## 2. Journal

- [x] 2.1 Add `journal.unresolved_tickers(db, owner_kind=, owner_id=)`, which returns symbol keys, and rebuild `has_unresolved` on it.

## 3. Booking sites

- [x] 3.1 `_apply_rebalance_trades` and `_record_trades` book `booking_quantity` and skip unfilled results. P&L sums only booked fills, and executed counts still count sent orders.
- [x] 3.2 Stop-loss:
  - skip a position with an unresolved order;
  - book only a filled sell;
  - when the sell is sent but not filled, still record the run and quarantine and send a pending notification.
- [x] 3.3 Scope liquidation books only filled sells, and counts and records only booked ones.
- [x] 3.4 The rebalance flow computes `blocked` after its reconcile and passes it to the executor.

## 4. Scheduled reconciliation

- [x] 4.1 `/ai-portfolio/reconcile-daily` runs the journal `reconcile_orders` for AI sessions once per session owner, with errors isolated per owner. `AIDailyReconcileResponse.orders_booked` reports the count.

## 5. Tests

- [x] 5.1 Executor tests:
  - async buys and sells are refreshed after the wait;
  - an unfilled order keeps a non-final status;
  - `booking_quantity` covers filled, partial and working orders;
  - a blocked ticker is skipped and its weight held as cash;
  - `execute_close` refreshes its sells.
- [x] 5.2 Booking tests:
  - a partial fill is booked at the filled quantity;
  - a working order is not booked, and its journal row stays unbooked;
  - reconcile later books it exactly once.
- [x] 5.3 Stop-loss tests:
  - a pending sell records the run and quarantine without booking;
  - the next scan does not sell again.
- [x] 5.4 `reconcile-daily` books a deferred AI fill and reports `orders_booked`.
- [x] 5.5 Gates: `uv run ruff check .`, `uv run mypy src/cadence`, full `pytest`, and `openspec validate fix-ai-book-filled-quantity --strict`.
