## MODIFIED Requirements

### Requirement: Dashboard health section

The dashboard SHALL show a "Health" section, alongside the Broker account tile, that surfaces
everything needing the operator's attention without opening bot details or the Admin page:

- **Bot ticks**: the time of the latest tick and its processed / failed counts; a red warning
  when ticks are stale (the market is open and no tick has run for more than 15 minutes); a red
  warning when the latest tick itself failed, with its error; and a list of failing bots, each
  with its display name linking to the bot, its consecutive failure count and error message.
- **Rebalance failures**: a list of portfolios whose latest rebalance failed, each with its name
  linking to the portfolio, its model and the failure error.
- **Retired models**: a list of portfolios still on a retired model, each linking to the portfolio,
  with a "Migrate to…" action that lets the user pick a non-retired model and move all portfolios
  on that retired model in one step, then refreshes the dashboard.
- **Account consistency**: counts of orphan positions, shortfalls, short positions and unresolved
  orders from the broker account overview, each non-zero count highlighted and the line linking to
  the Admin page; when all are zero it SHALL say the account matches Cadence's records. When the
  broker account cannot be read this line SHALL say so.

When nothing needs attention the section SHALL state that all is healthy. The section SHALL be
independent of the dashboard range and the equity-chart selection.

#### Scenario: All healthy

- **WHEN** ticks are current, no bot is failing, no rebalance failed, no portfolio uses a retired model and the account matches Cadence's records
- **THEN** the section SHALL show the latest tick and state that everything is healthy

#### Scenario: Stale ticks

- **WHEN** the overview reports ticks as stale
- **THEN** the section SHALL show a red warning that bot ticks have stopped running

#### Scenario: Failing bot is surfaced

- **WHEN** a bot has failed its last two ticks with a broker rejection
- **THEN** the section SHALL list it with a link to the bot, two consecutive failures and the
  rejection message

#### Scenario: Inconsistencies are counted

- **WHEN** the account has two short positions and one unresolved order
- **THEN** the section SHALL highlight two shorts and one unresolved order and link to the Admin
  page

#### Scenario: Failed rebalance is surfaced

- **WHEN** a portfolio's latest rebalance failed because the provider rejected its model
- **THEN** the section SHALL list the portfolio with its model and that error, and SHALL NOT state that everything is healthy

#### Scenario: Retired-model portfolios can be migrated

- **WHEN** two portfolios use a retired model and the user picks a non-retired model under "Migrate to…" and confirms
- **THEN** the UI SHALL request the migration, refresh the dashboard, and no longer list those portfolios as retired

## ADDED Requirements

### Requirement: Switch a session's AI model from the detail view

The paper-trading session detail view SHALL show the session's AI model and let the user change it to any non-retired model in the catalog, with retired models shown as such and not selectable. On confirming, the UI SHALL request the change and refresh the session on success; while in flight the control SHALL indicate progress, and a failure SHALL surface an error leaving the displayed model unchanged. The control SHALL be unavailable for archived sessions.

#### Scenario: Change the model

- **WHEN** a user selects another model on a session on a retired model and confirms
- **THEN** the UI SHALL request the change and, on success, show the new model

#### Scenario: Retired models are not choosable

- **WHEN** a user opens the model control
- **THEN** retired catalog models SHALL be marked retired and SHALL NOT be selectable

#### Scenario: Failed change surfaces an error

- **WHEN** the change request fails
- **THEN** the UI SHALL surface an error and leave the displayed model unchanged

### Requirement: Bounded loading and actionable error states

Every view that loads data from the API SHALL end its loading state within a bounded time: API requests SHALL time out, and a failed or timed-out request SHALL be retried at most once before the view shows an error state. The error state SHALL distinguish an unreachable or timed-out service from a server error and from an authorisation failure, SHALL give a short plain-language explanation, and SHALL offer a Retry control that re-requests the data. Client errors (4xx) SHALL NOT be retried automatically. The dashboard SHALL additionally show a banner "Broker unreachable — showing last known values" whenever the overview reports the broker as unreachable, while still rendering the available figures.

#### Scenario: Timeout ends the spinner

- **WHEN** the dashboard overview request does not complete within the request timeout
- **THEN** the dashboard SHALL replace the loading indicator with an error state that says the request timed out, with a Retry control

#### Scenario: Server error is explained

- **WHEN** a view's request fails with a server error
- **THEN** the view SHALL show an error state stating the service reported an error, with a Retry control

#### Scenario: Retry re-requests

- **WHEN** the user presses Retry on an error state
- **THEN** the view SHALL re-request the data and show the loading state until it resolves or fails again

#### Scenario: Broker outage banner

- **WHEN** the overview reports `broker_reachable` false
- **THEN** the dashboard SHALL show the "Broker unreachable — showing last known values" banner above the figures
