# portfolio-savings-plan Specification

## Purpose

Lets a user attach a recurring weekly or monthly savings plan (Sparplan) to an AI portfolio, so a fixed amount is added to the portfolio's capital on schedule and invested by its regular rebalances — the way a brokerage savings plan grows a real portfolio over time.

## Requirements

### Requirement: Define a savings plan for an AI portfolio

The system SHALL let a user with the trader role give an AI-managed paper-trading session (an AI portfolio) at most one savings plan. A plan consists of:

- an **amount** in USD: at least $1.00, with at most two decimal places;
- a **frequency**, either `weekly` or `monthly`;
- for a weekly plan, a **weekday** (Monday to Sunday); for a monthly plan, a **day of the month** from 1 to 28;
- an **active** flag. A paused plan books nothing.

A client SHALL be able to create a plan, read it, replace its amount, frequency, day and active flag, and remove it. A request with an invalid amount, an unknown frequency, a missing or out-of-range day, or a day field that does not match the frequency SHALL be rejected and change nothing. A plan SHALL NOT be created for a session that is stopped or archived. Strategy bots and bot orchestrators SHALL NOT have savings plans. A request for an unknown session SHALL fail as not found. A user SHALL only be able to read or manage plans on their own portfolios. Removing a plan SHALL keep the session's already-booked contributions. Deleting the session SHALL delete its plan and payment records.

#### Scenario: Create a monthly plan

- **WHEN** a trader creates a plan of $50 monthly on day 1 for their running AI portfolio
- **THEN** the system SHALL store the plan as active and return it with its next payment date

#### Scenario: One plan per portfolio

- **WHEN** a client creates a plan for a portfolio that already has one
- **THEN** the request SHALL be rejected as a conflict and the existing plan SHALL be unchanged

#### Scenario: Invalid plan rejected

- **WHEN** a client submits a monthly plan with day 31, a weekly plan without a weekday, or an amount of $0.50
- **THEN** the request SHALL be rejected as invalid and no plan SHALL be stored

#### Scenario: Stopped portfolio rejected

- **WHEN** a client creates a plan for a stopped or archived portfolio
- **THEN** the request SHALL be rejected and no plan SHALL be stored

#### Scenario: Viewer cannot manage plans

- **WHEN** a user with only the viewer role tries to create, change or remove a plan
- **THEN** the request SHALL be refused, and the user SHALL still be able to read the plan

#### Scenario: Removing a plan keeps past contributions

- **WHEN** a client removes a plan that has booked three payments
- **THEN** the plan SHALL be gone and the portfolio's contributed capital SHALL still include those three payments

### Requirement: Savings plan payment schedule

A plan's payment dates SHALL follow its schedule in the America/New_York calendar:

- a weekly plan pays on its weekday every week;
- a monthly plan pays on its day of the month every month.

A plan SHALL have a **next payment date**, which is always a schedule date. When a plan is created, resumed, or its frequency or day is changed, the next payment date SHALL be the first schedule date **after** the current date. No payment SHALL ever be made for a period before the plan existed or while it was paused. Changing only a plan's amount SHALL keep its next payment date, and the new amount SHALL apply from that payment on. Pausing a plan SHALL keep its schedule but book nothing until it is resumed.

#### Scenario: First weekly payment

- **WHEN** a weekly plan for Monday is created on Wednesday 2027-01-06
- **THEN** its next payment date SHALL be Monday 2027-01-11

#### Scenario: Created on the payment day

- **WHEN** a monthly plan for day 15 is created on 2027-01-15
- **THEN** its next payment date SHALL be 2027-02-15

#### Scenario: Resume does not back-pay

- **WHEN** a monthly plan for day 1 is paused in January and resumed on 2027-03-10
- **THEN** no payments SHALL be made for February or March, and its next payment date SHALL be 2027-04-01

#### Scenario: Amount change keeps the date

- **WHEN** a plan with next payment date 2027-02-01 has its amount changed from $50 to $75
- **THEN** its next payment date SHALL remain 2027-02-01 and that payment SHALL be $75

### Requirement: Book due savings plan payments

The system SHALL provide a job that books every due savings-plan payment. A plan is **due** when it is active, its session is neither stopped nor archived, and its next payment date is on or before the current America/New_York date. For each due plan, in order of the sessions' creation, the job SHALL take one of three paths:

1. **Book the payment.** When the owner's account has enough free capital, the job SHALL do all of the following in one unit of work:
   - record a capital contribution for the plan's amount, effective on the current date, exactly as a manual capital increase does;
   - record the payment as **booked**;
   - advance the plan's next payment date to the first schedule date after the current date.
2. **Skip the period.** When the owner's account does not have enough free capital, the job SHALL record the payment as **skipped** for insufficient capital and advance the next payment date the same way. It SHALL book no contribution.
3. **Defer.** When the owner's broker account cannot be read, the job SHALL book nothing and leave the plan unchanged, so a later run tries again.

Each plan SHALL receive at most one payment record per payment date, even when the job runs repeatedly or concurrently. When the job did not run on one or more payment dates, the next run SHALL make **one** payment for the plan and advance it past the current date. It SHALL NOT pay once per missed period. Booking a payment SHALL NOT submit any order.

#### Scenario: Payment booked on its date

- **WHEN** the job runs on 2027-02-01 for an active $50 monthly plan due that day, and the account has enough free capital
- **THEN** the session SHALL gain a $50 contribution effective 2027-02-01, the payment SHALL be recorded as booked, and the next payment date SHALL be 2027-03-01

#### Scenario: Repeated run books nothing more

- **WHEN** the job runs again on 2027-02-01 after the plan's payment was booked
- **THEN** no further contribution or payment record SHALL be created

#### Scenario: Missed runs collapse into one payment

- **WHEN** a weekly plan's payment dates 2027-01-11 and 2027-01-18 passed without the job running, and the job runs on 2027-01-20
- **THEN** exactly one payment SHALL be booked, and the next payment date SHALL be 2027-01-25

#### Scenario: Insufficient free capital skips the period

- **WHEN** a $50 payment is due but the owner's account has $30 of free capital
- **THEN** no contribution SHALL be booked, the payment SHALL be recorded as skipped for insufficient capital, and the next payment date SHALL advance

#### Scenario: Broker unavailable defers the payment

- **WHEN** a payment is due but the owner's broker account cannot be read
- **THEN** nothing SHALL be booked or recorded, the next payment date SHALL stay unchanged, and a later run SHALL try again

#### Scenario: Stopped, archived or paused plans are not paid

- **WHEN** a payment date arrives for a paused plan, or for a plan whose session is stopped or archived
- **THEN** the job SHALL book and record nothing for it

#### Scenario: No order on booking

- **WHEN** a payment is booked
- **THEN** no buy or sell order SHALL be submitted to the broker

### Requirement: Savings plan funding guard

Before booking a payment, the job SHALL compare the plan's amount with the owner's account **free capital**. Free capital is the same figure the dashboard's Broker account tile shows: the lower of the committed-cash check's difference for the owner and the account's buying power, where buying power is the lower of cash and margin buying power. When the free capital is at least the amount, the payment is fundable. When several of an owner's plans are due in one run, each booked payment SHALL reduce the free capital available to the next one.

#### Scenario: Enough free capital

- **WHEN** a $50 payment is due and the owner's free capital is $1,200
- **THEN** the payment SHALL be booked

#### Scenario: Earlier payment in the same run uses up capital

- **WHEN** an owner's free capital is $80 and two $50 payments are due in the same run
- **THEN** the first SHALL be booked and the second SHALL be skipped for insufficient capital

#### Scenario: Buying power caps free capital

- **WHEN** the cash check leaves $5,000 free but the account's cash buying power is $20
- **THEN** a $50 payment SHALL be skipped for insufficient capital

### Requirement: Savings plan payments are invested by the next scheduled rebalance

A booked payment SHALL become investable cash of the session, in the same way as a manual capital increase. It SHALL be deployed by the session's **next scheduled rebalance** at the session's existing rebalance cadence. Booking SHALL NOT trigger, advance or alter any rebalance. Booked payments SHALL count as capital contributions, so the session's contributed capital, time-weighted return and contribution-aware benchmark comparison treat them as added cash and not as gains.

#### Scenario: Daily portfolio invests the payment

- **WHEN** a $50 payment is booked for a daily-rebalanced portfolio
- **THEN** the portfolio's next daily rebalance SHALL size against its value including the $50

#### Scenario: Monthly portfolio holds the payment as cash

- **WHEN** a weekly payment is booked for a monthly-rebalanced portfolio in the middle of a month
- **THEN** the payment SHALL stay as cash until the portfolio's next monthly rebalance, and no extra rebalance SHALL run

#### Scenario: Payment is not counted as a gain

- **WHEN** a $50 payment is booked and no prices move
- **THEN** the session's contributed capital SHALL rise by $50 and its time-weighted return SHALL be unchanged

### Requirement: Savings plan payment history

The system SHALL keep every savings-plan payment record: its payment date, amount, outcome (booked, or skipped with its reason), and the time it was recorded. A client SHALL be able to read a portfolio's payment records, newest first, with a limit. The records SHALL remain readable after the plan is paused or changed.

#### Scenario: History lists booked and skipped payments

- **WHEN** a plan booked payments in January and March and skipped February for insufficient capital
- **THEN** the history SHALL list March booked, February skipped for insufficient capital, and January booked, in that order

### Requirement: Savings plan notifications

When a payment is booked, the system SHALL send the portfolio's owner a push notification naming the portfolio and the amount added, and stating that it will be invested at the next scheduled rebalance. When a payment is skipped for insufficient capital, the system SHALL send a push notification naming the portfolio, the amount and the reason. A notification failure SHALL NOT affect the booking.

#### Scenario: Booked payment notification

- **WHEN** a $50 payment is booked for the portfolio "Growth"
- **THEN** the owner SHALL receive a notification that $50 was added to "Growth" and will be invested at the next scheduled rebalance

#### Scenario: Skipped payment notification

- **WHEN** a $50 payment for "Growth" is skipped for insufficient capital
- **THEN** the owner SHALL receive a notification that the $50 savings-plan payment for "Growth" was skipped because the account lacks free capital

#### Scenario: Notifier failure is harmless

- **WHEN** sending the notification fails
- **THEN** the payment SHALL still be booked or skipped as decided

### Requirement: Cron-guarded savings plan trigger

The system SHALL expose the booking job as an endpoint guarded by the shared cron token. A request without a valid token SHALL be rejected and book nothing. The endpoint SHALL process every owner's due plans with that owner's own broker account and notifier. An owner whose credentials are unavailable SHALL be reported as skipped without affecting other owners. The response SHALL report the counts of booked and skipped payments and the skipped owners. The deployment SHALL schedule this endpoint **daily, before the morning rebalance**, so a payment booked on a rebalance day is investable by that day's rebalance.

#### Scenario: Valid cron trigger

- **WHEN** the cron job calls the endpoint with a valid token
- **THEN** due payments SHALL be processed and the response SHALL report the booked and skipped counts

#### Scenario: Missing token

- **WHEN** the endpoint is called without a valid cron token
- **THEN** the request SHALL be rejected and nothing SHALL be booked

#### Scenario: Scheduled before the rebalance

- **WHEN** the deployment's cron schedule is inspected
- **THEN** the savings-plan trigger SHALL run every day at a time before the daily rebalance trigger

### Requirement: Savings plan at build time and in the session read

The AI portfolio build request SHALL accept an optional savings plan. When it is present and valid, the build SHALL create the plan for the new session, active, with its next payment date computed from the build date. An invalid plan SHALL reject the build before anything is created. The session read SHALL include the session's plan (amount, frequency, day, active flag and next payment date), or none when the session has no plan.

#### Scenario: Build with a savings plan

- **WHEN** a trader builds an AI portfolio with a $50 weekly plan on Friday
- **THEN** the new session SHALL have an active $50 weekly plan whose next payment date is the first Friday after the build date

#### Scenario: Build with an invalid plan

- **WHEN** a build request carries a monthly plan with day 30
- **THEN** the build SHALL be rejected as invalid and no portfolio or session SHALL be created

#### Scenario: Session read without a plan

- **WHEN** a client reads a session that has no savings plan
- **THEN** the session's savings plan SHALL be empty
