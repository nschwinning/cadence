## 1. Journal booking

- [x] 1.1 `orders/journal.py` `mark_booked`: add `filled_quantity` / `filled_price`; write status + fill when the fill is supplied; set `settled_at` only when final and the fill is supplied; update the docstring
- [x] 1.2 `orders/reconcile.py` `_mark_booked`: pass the broker order's filled quantity and price
- [x] 1.3 `paper_trading/service.py` `book_fill`: accept `filled_quantity` and pass the fill to `mark_booked`; scope-change caller passes `result.filled_quantity or None`
- [x] 1.4 AI callers (`ai_portfolio/_helpers.py` build + rebalance/close, `ai_portfolio/stop_loss.py`) pass `tr.filled_quantity or None`; reconciliation's `_book_ai_session` passes `order.filled_quantity`
- [x] 1.5 `strategy_bots/engine.py` entry and exit pass `order.filled_quantity or None` and `order.filled_price`

## 2. Data repair

- [x] 2.1 Alembic migration (down_revision `f1b3d5e7a9c2`): un-settle booked, settled, non-admin rows whose broker status is non-null and not final; downgrade no-op
- [x] 2.2 Verify upgrade/downgrade/upgrade and `alembic check` on a scratch DB

## 3. Tests

- [x] 3.1 Journal: booking with a final fill records status/fill/price, settles, no drift; booking without fill stays unsettled; true over-booking still drifts
- [x] 3.2 AI run path: an order pending at submission and filled during the wait is booked with the real fill and no drift (close flow)
- [x] 3.3 Bot engine: an entry polled to filled records the real fill on the journal row
- [x] 3.4 Repair predicate: stale non-final settled rows are un-settled; final, admin and null-status rows untouched
- [x] 3.5 Gates: ruff, mypy, pytest
