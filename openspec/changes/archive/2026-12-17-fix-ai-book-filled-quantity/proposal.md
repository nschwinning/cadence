## Why

AI-portfolio runs (rebalance, close, stop-loss and scope-change liquidation) book every order the broker accepts at the quantity Cadence *asked for*, the moment it is accepted, even while it is still working or only partly filled. When the fill later differs (partial fill, cancel, a queued equity order that never fills) the ledger is wrong and the brokerage account shows an orphan or a shortfall. The order-tracking change made these visible as *fill drift*. This change stops them at the source.

## What Changes

- AI-portfolio runs wait a bounded time (the existing rebalance fill-wait timeout) for **every** order they submit to finish, not only the rebalance sells, and refresh each order's status, filled quantity and fill price.
- A run books an order only once the broker reports it **filled**, and books the **filled quantity** at the fill price. An order that is still working, partly filled or unknown when the wait ends is **not** booked by the run; its journal record stays open and reconciliation books the actual fill once the order is final.
- A rebalance does not trade a ticker for which the portfolio still has an unbooked, unresolved order. That ticker's weight is held as cash for the run and reported as not executed ("earlier order still open"). The stop-loss scan skips such a position in the same way, so a pending exit is never sent twice.
- A stop-loss whose sell is sent but not yet filled still records its run and quarantine. Its fill and realised P&L are booked by reconciliation.
- The scheduled AI reconciliation (`/ai-portfolio/reconcile-daily`) also runs the order-journal reconciliation for each account, so deferred fills are booked every day even when no run trades the portfolio. Its response gains an `orders_booked` count.
- The recorded trade details gain the filled quantity in the run statistics. The UI-facing action shape is unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ai-paper-trading`: AI-portfolio orders are booked at the broker-confirmed filled quantity only, and unfilled orders are left to reconciliation. Rebalance and stop-loss skip tickers with an open order. Scheduled reconciliation also resolves journaled orders.

## Impact

- Backend:
  - `ai_portfolio/executor.py`: `TradeResult.filled_quantity`; a general bounded fill wait; the rebalance's `blocked` tickers.
  - `ai_portfolio/_helpers.py`: the booking helpers.
  - `ai_portfolio/stop_loss.py`
  - `ai_portfolio/flows/rebalance.py`
  - `paper_trading/service.py`: scope liquidation.
  - `orders/journal.py`: an `unresolved_tickers` helper.
  - `api/routers/ai_portfolio.py` and `api/schemas.py`: `reconcile-daily`.
- No migration, no frontend change, no new setting. The existing `REBALANCE_SELL_FILL_TIMEOUT_SECONDS` and `REBALANCE_SELL_FILL_POLL_SECONDS` bound every wait.
- Behaviour with the immediate-fill stub broker is unchanged: every order is filled at once and booked in the same run.
