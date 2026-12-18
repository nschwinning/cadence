## ADDED Requirements

### Requirement: AI build form savings plan section

The AI portfolio build form SHALL offer an optional "Savings plan" section, off by default. When the user enables it, the form SHALL show:

- an amount in USD;
- a frequency choice of Weekly or Monthly;
- a weekday picker for Weekly (Monday to Sunday), or a day-of-month picker for Monthly (1 to 28).

The section SHALL explain that each payment is added as cash and invested at the portfolio's next scheduled rebalance. The form SHALL NOT submit while an enabled plan is invalid: an amount below $1.00, or a missing day. When the section is enabled, the build request SHALL carry the plan. When it is disabled, the build request SHALL carry no plan.

#### Scenario: Plan off by default

- **WHEN** the user opens the AI build form
- **THEN** the savings plan section SHALL be disabled and a build SHALL carry no plan

#### Scenario: Build with a monthly plan

- **WHEN** the user enables the section, enters $50, picks Monthly and day 1, and builds
- **THEN** the build request SHALL carry a $50 monthly plan on day 1

#### Scenario: Picker follows the frequency

- **WHEN** the user switches the frequency from Monthly to Weekly
- **THEN** the form SHALL show the weekday picker instead of the day-of-month picker

#### Scenario: Invalid amount blocks submit

- **WHEN** the section is enabled with an amount of $0
- **THEN** the build action SHALL be disabled

### Requirement: Savings plan card on the portfolio detail page

The AI portfolio detail page SHALL show a "Savings plan" card. When the portfolio has a plan, the card SHALL show:

- its amount;
- its schedule in words (for example "$50 monthly on day 1" or "$25 weekly on Friday");
- whether it is active or paused;
- its next payment date;
- the most recent payments, each with date, amount and outcome. Skipped payments SHALL be shown with their reason, stated in text and not by colour alone.

The card SHALL state that payments are invested at the next scheduled rebalance.

For users with the trader role, the card SHALL offer these actions:

- with a plan: "Edit" (the same fields as the build form), "Pause" or "Resume", and "Remove". "Remove" SHALL first ask for confirmation and state that past payments are kept.
- without a plan: "Set up savings plan".

The card SHALL refresh the plan, the payment list and the portfolio's figures after each action. Viewers SHALL see the card read-only. For a stopped or archived portfolio, the card SHALL show any plan read-only, state that no further payments will be made, and offer no "Set up" action.

#### Scenario: Plan details shown

- **WHEN** a user opens a portfolio with an active $50 monthly plan on day 1, next payment 2027-03-01
- **THEN** the card SHALL show "$50 monthly on day 1", Active, and 2027-03-01 as the next payment

#### Scenario: Skipped payment visible

- **WHEN** the plan's latest payment was skipped for insufficient capital
- **THEN** the card SHALL list it as skipped with the reason in text

#### Scenario: Set up from the detail page

- **WHEN** a trader opens a running portfolio without a plan, selects "Set up savings plan", enters $25 weekly on Friday and saves
- **THEN** the card SHALL show the new active plan with its next payment date

#### Scenario: Pause and resume

- **WHEN** a trader pauses an active plan
- **THEN** the card SHALL show it as paused and offer "Resume"

#### Scenario: Remove requires confirmation

- **WHEN** a trader selects "Remove"
- **THEN** a confirmation SHALL state that past payments are kept, and nothing SHALL be removed if the trader cancels

#### Scenario: Viewer sees no actions

- **WHEN** a viewer opens a portfolio with a plan
- **THEN** the card SHALL show the plan and its payments with no Set up, Edit, Pause, Resume or Remove action
