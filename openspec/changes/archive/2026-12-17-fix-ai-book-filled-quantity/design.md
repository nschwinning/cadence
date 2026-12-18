## Context

Today `AIPortfolioExecutor._submit_intent` and `execute_close` return an executed `TradeResult` with `shares = requested quantity` for any order the broker accepts (`FILLED`, `SUBMITTED`, `PARTIALLY_FILLED`). The four booking sites then call `paper_service.book_fill(quantity=tr.shares)` and mark the journal row booked:

- `_helpers._apply_rebalance_trades`, used by rebalance and close
- `_helpers._record_trades`, used by the legacy build
- `stop_loss._stop_out_position`
- `paper_trading.service` scope liquidation

As a result a working or partly filled order is booked at the full quantity, and the journal reconciler, which only books *unbooked* rows, can no longer correct it. The rebalance already polls its sells (`_await_sell_fills`) but throws away the refreshed orders. The strategy-bot engine already does the right thing: it books only `FILLED` orders at `filled_quantity`, and it skips symbols with an unresolved journal row (`has_unresolved`).

## Goals / Non-Goals

**Goals:**
- An AI-portfolio ledger only ever moves by a broker-confirmed fill, at the filled quantity.
- An order whose fill is not final during the run is booked exactly once later, by the journal reconciler.
- A ticker with an open order is not traded again until that order resolves.

**Non-Goals:**
- Changing the strategy-bot engine. It already books filled quantity.
- Correcting rows that are already booked with drift. Order tracking surfaces them and the admin tools fix them.
- Changing lease lengths, timeouts or retry counts.
- Frontend changes.
- Making the opening-allocation readiness gate (`build_orders_settled`) journal-aware. The per-ticker block covers the same risk at a finer grain.

## Decisions

1. **`TradeResult.filled_quantity`**, set from the broker order. A new `AIPortfolioExecutor._await_fills(results) -> bool` replaces `_await_sell_fills`. It polls `broker.get_order` for every executed, non-final result until all are final or the configured `REBALANCE_SELL_FILL_TIMEOUT_SECONDS` elapses. It writes `order_status`, `filled_quantity` and `filled_price` back onto each result, and `price` becomes `filled_price` when the broker gives one.
   - The rebalance still gates its buys on the sells' result, then waits on its buys.
   - `execute_close` waits once over all of its sells.
   - Reusing the existing setting keeps the change config-free.

2. **One booking rule, `booking_quantity(tr) -> float | None`** in the executor module. It returns `tr.filled_quantity or tr.shares` only when `tr.executed` and the status is `FILLED`, and `None` otherwise.
   - The `or tr.shares` fallback mirrors the bot engine and covers brokers that report `FILLED` without a quantity (the stub's test doubles). Real Alpaca always reports `filled_qty` for a filled order.
   - Every booking site books that quantity and skips the result when it is `None`.
   - A `CANCELLED` order with a partial fill is deliberately left to the reconciler. The reconciler already books the partial filled quantity of a final order, and handling it in one place avoids two code paths.

3. **No booking means no journal mark.** The run leaves the row `submitted` under its 30-minute lease.
   - Every AI run reconciles before trading, and now so does the daily reconcile job, so the row is booked on the first pass after its lease expires and its order is final.
   - Ending the lease early is unnecessary: the next run is hours away.

4. **`journal.unresolved_tickers(db, owner_kind, owner_id) -> set[str]`** returns the symbol keys of unbooked, unresolved rows. `has_unresolved` is rewritten on top of it.
   - The rebalance flow computes the set right after its `reconcile_orders` call and passes it as `blocked` to `execute_rebalance`.
   - In phase 0a a blocked ticker is skipped like a market-closed equity: "earlier order still open".
   - The weight held out is `max(target weight, current holding / base)`. If an exit is still pending, the held value is not freed cash, so redeploying it would size buys against money the portfolio does not have yet.
   - The stop-loss checks `has_unresolved` after its reconcile and before selling.

5. **Stop-loss with a pending sell** still records the run and the quarantine, with realised P&L 0 for the run, and sends its notification marked as pending. This keeps the cooldown in force, so the position cannot be re-bought the moment the reconciler books the exit. The reconciler books the trade, with signal type `stop_loss_close_reconciled` per the journal purpose, and its P&L.
   - Scope liquidation counts and records only the sells it booked. Unfilled ones are left to the reconciler and still appear in the run details.

6. **Counting.** `_apply_rebalance_trades` keeps counting *sent* orders as executed. That figure drives `orders_executed`, the event status and notifications, and those describe what the run did. Realised P&L sums only booked fills.

7. **`/reconcile-daily`** additionally runs `reconcile_orders(owner_kind=AI_SESSION, account_user_id=owner)` once per distinct session owner, using that owner's broker, with a try/except per owner. `AIDailyReconcileResponse` gains `orders_booked: int = 0`, which is additive.

## Risks / Trade-offs

- **[Longer runs]** A close or liquidation while the equities market is shut now waits up to the fill-wait timeout (30 s by default), because queued equity orders cannot fill.
  → It is bounded and only affects orders that would otherwise be booked wrongly. Stop-loss already skips equities while the market is closed.
- **[Delayed ledger]** A deferred fill appears in the ledger only at the next reconcile: the next run, the daily job, or the admin "reconcile" action.
  → This is acceptable: a wrong ledger is worse than a late one, and order tracking shows the order as pending meanwhile.
- **[Run totals]** Session `total_trades` and `total_pnl` are not incremented for fills the reconciler books later. That was already true for every reconciled fill.
  → The ledger and the closed positions stay correct, and those are what valuation reads.
