## Context

The existing pieces this change builds on:

- **Contributions:** `paper_trading.service.increase_session_capital` already does everything one payment needs. It appends a `SessionCapitalEvent` (amount, `effective_date`) and raises `allocated_capital` in one commit. Derived cash, TWR, the contribution-aware benchmark overlay and rebalance sizing all already handle such events. It always commits itself and stamps the UTC date.
- **Cron jobs:** they are cron-token endpoints iterating owners through `credentials.jobs.OwnerJobs`, which gives each owner a `broker` and a `notifier`, or a skipped-owner entry. See `scan-stop-losses` in `api/routers/ai_portfolio.py`. `tests/test_cron_schedule_coverage.py` fails if a cron endpoint lacks a crontab entry in `docker-compose.yml`.
- **Free capital:** the "free capital" figure exists only in the frontend (`AccountStateTile.tsx`): `min(cash_check.difference, min(buying_power, cash_buying_power))`. Its inputs come from `broker_account.service.account_overview` / `committed_cash(owner=...)`.
- **Build:** the AI build endpoint queues the work. Request fields are copied into `AIBuildParams` (`ai_portfolio/params.py`, serialised into the event), and `flows/build.py` creates the session shell via `paper_service.create_session`.
- **Rebalance cadence:** daily, weekly and monthly sessions share the 09:35 ET weekday rebalance cron. Weekly and monthly sessions are due once per ISO week or calendar month. The scheduled rebalance for a session runs at most once per its period, which is why a payment simply waits for it.

## Goals / Non-Goals

**Goals:**
- A payment is the same thing as a manual capital increase, so all analytics stay correct without changes.
- Booking is idempotent, and safe under repeated or overlapping cron runs.
- The free-capital rule is identical to what the dashboard tile shows.

**Non-Goals:**
- Investing a payment immediately, or triggering an extra rebalance.
- Plans for strategy bots or orchestrators.
- Withdrawal plans (Entnahmeplan).
- Bi-weekly or quarterly frequencies.
- Scheduling payments on days 29–31.
- Back-paying missed periods.
- Health-section or dashboard surfacing of skipped payments.

## Decisions

### Data model: plan table + payment table, one migration

- **`session_savings_plans`:**
  - `id`;
  - `session_id` (FK, `ON DELETE CASCADE`, **unique**, which enforces one plan per session);
  - `amount` (Float, validated to at most two decimals at the API, matching `allocated_capital` and the other money columns);
  - `frequency` as a non-native string enum (`weekly` | `monthly`);
  - `weekday` (smallint 0–6, Monday=0, nullable) and `day_of_month` (smallint 1–28, nullable);
  - `active` (bool);
  - `next_payment_date` (date);
  - `created_at`, `updated_at`;
  - CHECK constraints keep exactly one day field set for the frequency.
- **`savings_plan_payments`:**
  - `id`;
  - `plan_id` (nullable FK, `ON DELETE SET NULL`, so the history survives plan removal);
  - `session_id` (FK, `ON DELETE CASCADE`; denormalised so the history stays readable through the session);
  - `payment_date` (the due date that was consumed);
  - `amount`;
  - `outcome` (`booked` | `skipped_insufficient_capital`);
  - `capital_event_id` (nullable FK to `session_capital_events`);
  - `created_at`.
  - **Unique `(session_id, payment_date)`** is the idempotency backstop.

*Alternative considered:* columns on `paper_trading_sessions`. Rejected: they would widen a hot table, and payment history needs its own table anyway.

*Why history survives plan removal:* the spec keeps booked contributions after removal. Keeping the payment rows too, readable through the session, costs nothing and explains the contributions.

### Schedule: stored `next_payment_date`, advanced on booking

- `next_payment_date` is computed when the plan is created, resumed, or has its frequency or day changed. It is the first schedule date strictly after today (ET).
- A booked or skipped payment sets it to the first schedule date strictly after the run's date.
- A pure function `next_payment_date(frequency, weekday, day_of_month, after: date) -> date` in `savings_plans/schedule.py` is unit-tested over month ends, year ends and weekdays.

This makes "due" a cheap indexed query (`active AND next_payment_date <= today`) and gives catch-up-collapse for free: one row per run, then jump past today.

*Alternative considered:* deriving due-ness from the payment history (last payment's period vs the current period). Rejected: it needs period arithmetic on every run, and it makes "no back-pay after resume" depend on an extra `resumed_at` column.

**Days 1–28 only**, so every month has the day. This avoids the clamping rules for days 29–31.

### Booking: per-plan transaction, row lock, shared contribution primitive

- **Shared primitive:** refactor `increase_session_capital` into a non-committing primitive, `record_capital_contribution(db, row, amount, effective_date)`, plus the existing committing wrapper. The manual endpoint keeps its behaviour, with UTC date stamping unchanged.
- **Job loop:** the job (`savings_plans.service.book_due_payments(db, *, broker, notifier, owner, today)`) loads the owner's due plans, ordered by session `created_at`. For each plan it takes three steps:
  1. **Lock and re-check:** `SELECT ... FOR UPDATE` on the plan row, then re-check that the plan is still due. This prevents two overlapping runs from both booking.
  2. **Write one unit of work:** decide the outcome; insert the payment row; when booked, record the contribution with `effective_date=today_et`; advance `next_payment_date`.
  3. **Commit, then notify:** commit, then notify best-effort. A notification is never inside the transaction.
- A unique-constraint violation on the payment row is caught, rolled back and treated as "already done".
- `today` is the ET date, injected for tests.

The contribution's `effective_date` is the **ET** date, not UTC. A 09:00 ET run is the same date in both, but the job passes it explicitly so tests and odd schedules stay correct.

### Funding guard: backend `free_capital` helper, computed once per owner per run

Add `broker_account.service.free_capital(db, broker, owner) -> float | None`, which returns `None` when the broker raises `BrokerError`.

- It mirrors the tile exactly: `account_cash = cash − short_proceeds`; `difference = committed_cash(...).difference`; buying power = `min(buying_power, cash_buying_power or buying_power)`; result = `min(difference, buying power)`.
- The job calls it once per owner and decrements a local remaining figure by each booked amount. A booked payment raises the session's committed cash by exactly that amount, so this equals recomputing, without N broker calls.
- `None` means the job defers all of that owner's due plans, touching nothing.
- The tile keeps its own frontend computation. It reads the same backend fields, so the two cannot drift unless the formula changes. A backend unit test pins the formula against the tile's documented scenarios.

*Alternative considered:* no guard, letting the cash check go into shortfall. Rejected: it silently over-commits the shared paper account, and the user already chose skip + notify.

### Cron wiring

New endpoint `POST /api/v1/savings-plans/book-due`. Its router module is `api/routers/savings_plans.py`, mounted under `/api/v1`. It:

- is cron-token guarded;
- iterates the owners of sessions with due plans via `OwnerJobs`;
- returns `{payments_booked, payments_skipped, skipped_owners}`.

`docker-compose.yml` gains `SAVINGS_PLAN_SCHEDULE` (default `0 9 * * *`, every day at 09:00 ET, before the 09:35 rebalance), a `savings-plan.sh` trigger script and a crontab line. The README documents it. The job runs daily including weekends because booking needs no market, so weekend payment dates are booked on the day.

### API

All management routes are under `/api/v1/paper-trading/sessions/{session_id}/savings-plan`:

- `GET` → plan or `404 no plan`. Readable with `ReadSession`.
- `POST` → create. `409` if one exists; `409` for a stopped or archived session.
- `PUT` → replace amount, frequency, day and active. It recomputes `next_payment_date` when the frequency or day changed, or when the plan goes paused→active.
- `DELETE` → remove. Payment history is kept.
- `GET .../savings-plan/payments?limit=` → newest first. Default 10, max 100.

Mutations use `ActSession` (trader + owner), like `/capital`.

`PaperTradingSessionRead` gains `savings_plan: SavingsPlanRead | None`, loaded by a `selectinload` on a `savings_plan` relationship (`uselist=False`). `AIPortfolioBuildRequest` gains `savings_plan: SavingsPlanInput | None`; Pydantic validation rejects an invalid plan with 422 before the build is queued. `AIBuildParams` carries it into the event, and `flows/build.py` creates the plan right after `create_session`, in the same transaction.

### Notifications

New formatters live in `savings_plans/notifications.py`, sent through the owner's notifier with the existing `_notify_safely` pattern:

- **Booked:** title "Cadence: {portfolio} savings plan", body "$50.00 added; invested at the next scheduled rebalance".
- **Skipped:** "$50.00 savings-plan payment skipped — not enough free capital (available $30.00)".

### Frontend

- **Types and client:**
  - `types/api.ts` gains `SavingsPlan`, `SavingsPlanPayment` and `SavingsPlanInput`, plus `savings_plan` on the session and build request types.
  - New `api/savingsPlans.ts` follows the per-resource client pattern (query keys, raw functions, TanStack hooks). Mutations invalidate the session detail and the plan/payment queries.
- **Shared fields:** a `SavingsPlanFields` component (amount + frequency + weekday or day picker), used by both the build form section in `BuildAIPortfolioCard.tsx` and the edit dialog in the new `SavingsPlanCard` on `PaperTradingSessionPage.tsx`, placed next to the existing "Add capital" control.
- **Schedule text:** a pure `describeSchedule(plan)` helper ("$50 monthly on day 1") with unit tests.

## Risks / Trade-offs

- **A monthly-rebalanced portfolio holds weekly payments as cash for up to a month.** It drags slightly on returns. This is by user choice; the card and notification state that payments are invested at the next scheduled rebalance.
- **Free capital is a snapshot.** A bot buying between the guard and the rebalance can still consume the cash. → Same exposure as a manual capital increase or a new build. The cash check and dashboard warnings surface it, and the order journal's long-only guard prevents shorts.
- **Two owners sharing one Alpaca account (legacy owner):** the free-capital figure is per owner's cash check, the same limitation as the tile. → Acceptable; it matches what the user sees.
- **Clock and timezone:** the cron is in ET (`CRON_TZ`) while the backend computes `today` in ET explicitly. → Neither depends on the container's UTC clock.
- **Skipped periods are not retried later in the period.** → Predictable and simple. The user is notified and can add capital manually.

## Migration Plan

1. Alembic migration creating both tables with indexes and constraints. Purely additive; existing sessions have no plan. Verify upgrade/downgrade on a scratch DB, never the dev DB.
2. Deploy the backend and frontend, then the compose change: the cron sidecar picks up `SAVINGS_PLAN_SCHEDULE`.
3. **Rollback:** remove the crontab line (no payments are booked) and downgrade the migration. Already-booked payments are ordinary capital contributions and stay valid.
