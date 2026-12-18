## 1. Data model and migration

- [x] 1.1 Create the `cadence/savings_plans/` package (`models.py`, `constants.py`, `errors.py`, `schedule.py`, `service.py`, `notifications.py`). Add `SavingsPlanFrequency` (`weekly`/`monthly`) and `PaymentOutcome` (`booked`/`skipped_insufficient_capital`). Verify the package imports cleanly under `uv run mypy src/cadence`.
- [x] 1.2 Add the `SessionSavingsPlan` and `SavingsPlanPayment` ORM models per design, with a `savings_plan` relationship (`uselist=False`) on `PaperTradingSession`. Include:
  - unique `session_id` on the plan;
  - CHECK constraints so the day field matches the frequency, weekday 0–6, day 1–28 and amount ≥ 1;
  - unique `(session_id, payment_date)` on payments;
  - `plan_id` `SET NULL` and `session_id` `CASCADE`.

  Verify with mypy.
- [x] 1.3 Add an Alembic migration (down_revision = current head `b3d5f7a9c1e2`) creating both tables, constraints and indexes, including one on `(active, next_payment_date)`. Verify `upgrade head` → `downgrade -1` → `upgrade head` on a scratch Postgres DB (never the dev `cadence` DB), then drop `cadence_test` so tests rebuild the schema.

## 2. Schedule and contribution primitive

- [x] 2.1 Implement the pure `next_payment_date(frequency, weekday, day_of_month, after)` function (first schedule date strictly after `after`). Unit tests should cover:
  - weekly on the same weekday (rolls a full week);
  - monthly before, on and after the day;
  - the December → January rollover;
  - day 28 in February.
- [x] 2.2 Refactor `paper_trading.service.increase_session_capital` into a non-committing `record_capital_contribution(db, row, amount, effective_date)` plus the existing committing wrapper. Verify the existing capital-increase tests still pass unchanged.
- [x] 2.3 Add `broker_account.service.free_capital(db, broker, owner) -> float | None`, mirroring the dashboard tile formula (cash-check difference capped by `min(buying_power, cash_buying_power)`; `None` on `BrokerError`). Unit tests should cover healthy, buying-power-capped, margin-not-inflating, shorts-excluded and broker-error cases.

## 3. Plan management service and API

- [x] 3.1 Implement the service functions `create_plan`, `get_plan`, `update_plan`, `delete_plan` and `list_payments`, covering:
  - validation (amount ≥ $1 with ≤ 2 decimals, frequency/day consistency);
  - one plan per session (conflict error);
  - refusal for stopped or archived sessions;
  - `next_payment_date` set on create and recomputed on frequency/day change or resume, but not on an amount-only change;
  - delete keeps the payment rows.

  Add tests for each scenario of "Define a savings plan" and "Savings plan payment schedule".
- [x] 3.2 Add the Pydantic schemas `SavingsPlanInput`, `SavingsPlanRead` (including `next_payment_date`), `SavingsPlanPaymentRead` and `SavingsPlanBookResponse` in `api/schemas.py`, and add `savings_plan: SavingsPlanRead | None` to `PaperTradingSessionRead` (loaded eagerly). Verify an API test that a session without a plan returns `savings_plan: null`.
- [x] 3.3 Add the routes under `/paper-trading/sessions/{id}/savings-plan` (GET/POST/PUT/DELETE + `/payments`):
  - `ReadSession` for reads, `ActSession` for mutations;
  - map domain errors to 404/409/422.

  Verify API tests for create/read/update/pause/resume/delete, viewer refused (403), another user's session refused, and an unknown session (404).

## 4. Booking job, funding guard and notifications

- [x] 4.1 Implement `book_due_payments(db, *, broker, notifier, owner, today)`:
  - due query ordered by session `created_at`;
  - per plan: `FOR UPDATE` lock and due re-check;
  - compute the free capital once and decrement it locally;
  - booked path: payment row + `record_capital_contribution(effective_date=today)` + advance, in one commit;
  - skipped path: payment row + advance;
  - unique violation → rollback and treat as done;
  - broker unavailable (`None`) → touch nothing.

  Add tests for every scenario of "Book due savings plan payments" and "Savings plan funding guard": repeated run, missed runs collapsing to one, two payments sharing $80, and paused/stopped/archived plans ignored.
- [x] 4.2 Verify that no broker order is submitted while booking (test with a broker that fails on `submit_order`). Verify that a booked payment leaves the TWR unchanged with flat prices, and that the next rebalance sizes against value including the payment.
- [x] 4.3 Implement the booked and skipped push formatters and best-effort sending after commit. Add tests for the message text, and that a raising notifier does not undo the booking.
- [x] 4.4 Add the cron-token endpoint `POST /api/v1/savings-plans/book-due` (new `api/routers/savings_plans.py`, mounted under `/api/v1`), iterating owners with due plans via `OwnerJobs` and returning the booked/skipped counts plus skipped owners. Add API tests for a valid token, a missing token (rejected, nothing booked), and an owner without keys being skipped while others proceed.

## 5. Build integration

- [x] 5.1 Add an optional `savings_plan: SavingsPlanInput | None` to `AIPortfolioBuildRequest`, carry it through `AIBuildParams` (`to_dict`/`from_dict`), and create the plan in `flows/build.py` right after `create_session`, in the same transaction. Verify tests that:
  - a build with a weekly Friday plan yields an active plan with the first Friday after the build date;
  - an invalid plan returns 422 with no portfolio/session/event created;
  - a build without a plan has none.

## 6. Deployment

- [x] 6.1 Add `SAVINGS_PLAN_SCHEDULE` (default `0 9 * * *`), the `savings-plan.sh` trigger script, the chmod entry and the crontab line to the cron service in `docker-compose.yml`, and document the job in the README cron list. Verify `tests/test_cron_schedule_coverage.py` passes (and fails if the crontab line is removed).

## 7. Frontend

- [x] 7.1 Add the `SavingsPlan`, `SavingsPlanPayment` and `SavingsPlanInput` types and the `savings_plan` fields to `types/api.ts`, plus a new `api/savingsPlans.ts` client (query keys, raw functions, hooks; mutations invalidate the session detail and plan/payment queries). Verify with vitest client tests and `npx tsc -p tsconfig.app.json --noEmit`.
- [x] 7.2 Add a `describeSchedule` helper ("$50 monthly on day 1", "$25 weekly on Friday") and a shared `SavingsPlanFields` component (amount, Weekly/Monthly, weekday or 1–28 day picker, validity). Verify with vitest tests for the text, the picker switching and the validity rules.
- [x] 7.3 Add the optional "Savings plan" section to `BuildAIPortfolioCard.tsx`: off by default, includes the explanation, blocks submit when invalid, and sends `savings_plan` only when enabled. Verify the vitest scenarios from "AI build form savings plan section".
- [x] 7.4 Add `SavingsPlanCard` to `PaperTradingSessionPage.tsx` with:
  - plan details, the next payment date and recent payments (skipped reasons shown in text);
  - the set up / edit / pause / resume / remove (with confirmation) actions for traders only;
  - a read-only state for viewers and for stopped/archived portfolios.

  Verify the vitest scenarios from "Savings plan card on the portfolio detail page".

## 8. Verification

- [x] 8.1 Run the backend gates `cd backend && uv run ruff check . && uv run mypy src/cadence && uv run pytest`, then the frontend gates `cd frontend && npx tsc -p tsconfig.app.json --noEmit && npx vitest run`. All green; tear down any test DB container started for the run.
- [x] 8.2 Run `openspec validate add-portfolio-savings-plan --strict` and confirm it is valid.
