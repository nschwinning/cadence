## Why

Today an AI portfolio's capital only grows when the user clicks "Add capital" on its detail page. Brokerages offer a savings plan (Sparplan) that adds a fixed amount every week or month. Without one, Cadence can't simulate the most common real-world way of building a portfolio, where steady contributions flow into the strategy over time. The building blocks already exist: dated capital contributions, contribution-aware returns, and rebalances that invest available cash.

## What Changes

- An AI portfolio can have **one recurring savings plan**. The plan has:
  - a positive USD amount;
  - a frequency, **weekly** (on a chosen weekday) or **monthly** (on a chosen day of the month, 1–28);
  - an active/paused state.
- Strategy bots and bot orchestrators get **no** savings plan.
- Each due payment is **booked exactly like a manual capital increase**: a dated contribution is recorded and the portfolio's cash rises. **No order is placed.** The money is invested by the portfolio's **next scheduled rebalance**, at whatever daily, weekly or monthly cadence the portfolio already has.
- Payments are booked by a **new cron-guarded daily job**, scheduled in the compose cron sidecar before the morning rebalance. The job:
  - books each due payment at most once;
  - turns missed days into one late payment, never several;
  - never back-pays periods from before the plan existed or while it was paused.
- **Funding guard:** before booking, the job checks the owner's account free capital (the same figure as the dashboard's Broker account tile). If it cannot cover the payment, that period is **skipped**. The skip is recorded and the user gets a push notification. If the broker cannot be read, nothing is booked and the next run tries again.
- Paused, stopped and archived portfolios never receive payments.
- **UI:**
  - The AI build form can set up a savings plan (optional; off by default).
  - The portfolio detail page shows the plan with its next payment date and recent payments, including skipped ones. Traders can create, edit, pause/resume and remove it there.
- The user gets a push notification when a payment is booked, as well as when one is skipped.

## Capabilities

### New Capabilities
- `portfolio-savings-plan`: recurring weekly/monthly contributions to an AI portfolio. Covers the plan definition and its management API, the due-date schedule, the cron-guarded booking job with idempotency and catch-up rules, the free-capital funding guard, payment history and notifications.

### Modified Capabilities
- `app-shell`: ADDED requirements for the savings-plan section of the AI build form and the savings-plan card on the portfolio detail page. Existing requirements stay unchanged.

## Impact

- **Backend:**
  - New `savings_plans` package (models / service / constants / errors). Two new tables, the plan and its per-period payment records, in a single Alembic migration.
  - The manual capital increase in `paper_trading/service.py` is split so the job can record a contribution in its own transaction with an explicit effective date. The manual endpoint keeps its behaviour.
  - New backend free-capital helper in `broker_account/service.py`, mirroring the Broker account tile's formula.
  - New API routes for reading and managing a portfolio's plan, plus a cron endpoint for booking due payments. The AI build request gains an optional plan. The session read gains the plan summary.
- **Deployment:** new `SAVINGS_PLAN_SCHEDULE` crontab entry and trigger script in `docker-compose.yml`, documented in the README. This is enforced by the cron-coverage test.
- **Frontend:** build form section in `BuildAIPortfolioCard.tsx`; a savings-plan card on `PaperTradingSessionPage.tsx`; new types and an API client.
- **No change** to rebalance sizing, order execution, valuation or return analytics: payments flow through the existing contribution path, which these already handle.
