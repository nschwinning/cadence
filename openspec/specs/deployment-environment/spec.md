# deployment-environment Specification

## Purpose

Identify each Cadence deployment (e.g. QA on a paper account, PRD on a live account): report its configured environment name and the account mode verified against the broker, refuse orders when the account does not match the configuration or is live without an explicit opt-in, and show the environment in the application header on every page.

## Requirements

### Requirement: Environment identity

Each Cadence deployment SHALL have an environment name taken from the `CADENCE_ENVIRONMENT`
setting (default `QA`). The system SHALL report, without exposing any secret, the environment
name, the configured account mode (`mock` when the Alpaca stub is enabled, otherwise paper when `ALPACA_PAPER` is on and live when it
is off), the verified
account mode (`paper`, `live`, `mock` or `unknown`), whether the two disagree, whether trading is enabled,
and the reason when it is not.

#### Scenario: Paper QA deployment

- **WHEN** a deployment named `QA` is configured for paper and its keys are accepted by the paper
  endpoint
- **THEN** it SHALL report environment `QA`, configured and verified mode `paper`, no mismatch,
  and trading enabled

#### Scenario: Default name

- **WHEN** `CADENCE_ENVIRONMENT` is not set
- **THEN** the environment name SHALL be `QA`

#### Scenario: Mocked DEV deployment

- **WHEN** a deployment named `DEV` runs with the Alpaca stub enabled
- **THEN** it SHALL report environment `DEV`, configured and verified mode `mock`, no mismatch,
  and trading enabled

### Requirement: Verified account mode

The system SHALL verify the account mode against the broker rather than trust the configuration:
it SHALL read the account on the configured endpoint, and when the broker rejects the
credentials there it SHALL read the account on the other endpoint, without placing or changing
anything. The verified mode SHALL be the endpoint whose read succeeded; when neither succeeds it
SHALL be `unknown`. A verified mode different from the configured mode SHALL be a
mismatch, except that a verified `mock` account SHALL never be a mismatch (it cannot trade real
money). The
result SHALL be cached for a short period so checks do not call the broker on every request. The
stub broker SHALL report a `mock` account.

#### Scenario: Live keys on a paper configuration

- **WHEN** `ALPACA_PAPER` is on but the paper endpoint rejects the keys and the live endpoint
  accepts them
- **THEN** the verified mode SHALL be `live` and a mismatch SHALL be reported

#### Scenario: Broker unreachable

- **WHEN** neither endpoint can be read
- **THEN** the verified mode SHALL be `unknown` and no mismatch SHALL be reported

### Requirement: Trading guard

Every order the system submits, through the single order path, SHALL first pass the trading
guard. The guard SHALL refuse the order, with a reason naming the cause, when the verified account
mode mismatches the configuration, or when the verified mode is live and `ALPACA_ALLOW_LIVE` is
not set. A refused order SHALL NOT be recorded in the order journal or sent to the broker, and
SHALL fail as an order error so its caller records the failure as for any rejected order.
Reading accounts, positions and prices, valuation and snapshots SHALL NOT be affected.

#### Scenario: Mismatch blocks trading

- **WHEN** the verified mode mismatches the configuration and a bot tries to buy
- **THEN** the order SHALL be refused with the mismatch reason, nothing SHALL be journaled or
  sent, and the bot's tick failure SHALL be recorded

#### Scenario: Live account needs the explicit opt-in

- **WHEN** the account is verified live, matches the configuration, and `ALPACA_ALLOW_LIVE` is not
  set
- **THEN** every order SHALL be refused and trading SHALL be reported disabled with that reason

#### Scenario: Live PRD trades with the opt-in

- **WHEN** the account is verified live, matches the configuration, and `ALPACA_ALLOW_LIVE` is set
- **THEN** orders SHALL be submitted as usual

#### Scenario: Unknown mode does not block

- **WHEN** the verified mode is `unknown` because the broker cannot be reached
- **THEN** the guard SHALL NOT refuse orders on that ground (the broker call itself fails)

### Requirement: Environment badge in the application header

Every page SHALL show an environment badge in the application header with the environment name
and the verified account mode. Each state SHALL have its own colour so it can be told apart by
colour alone: a neutral (grey) badge for a paper account (e.g. `QA · Paper`); a solid red badge
for a live account with trading enabled (e.g. `PRD · Live`) — red is reserved for real money; an
amber warning badge with a warning icon when trading is blocked, by a mismatch (`Account mismatch
— trading blocked`) or by the missing live opt-in (`Live — trading disabled`); a blue badge for a mocked account (e.g. `DEV · Mock`); and a grey outlined
badge with the environment name and `account unknown` while the account mode is unknown. The
badge's tooltip SHALL give the reason when trading is disabled. The badge SHALL refresh
periodically.

#### Scenario: QA paper badge

- **WHEN** a user opens any page of a QA deployment on a paper account
- **THEN** the header SHALL show a neutral `QA · Paper` badge

#### Scenario: PRD live badge

- **WHEN** a user opens any page of a PRD deployment on a live account with trading enabled
- **THEN** the header SHALL show a solid red `PRD · Live` badge

#### Scenario: Mismatch warning

- **WHEN** the deployment reports a mismatch
- **THEN** the header SHALL show an amber `Account mismatch — trading blocked` warning with a
  warning icon, distinct in colour from the red live badge

#### Scenario: DEV mock badge

- **WHEN** a user opens any page of a DEV deployment running the Alpaca stub
- **THEN** the header SHALL show a blue `DEV · Mock` badge, distinct in colour from the paper,
  live and warning badges

### Requirement: Fully mocked brokerage

When the Alpaca stub is enabled, no part of the system SHALL contact Alpaca: orders, positions,
quotes, the market clock and tradability checks SHALL use the stub broker; strategy-bot bars SHALL
use the stub market data; and news headlines and news-sentiment retrieval SHALL return no news
without any network call, even when Alpaca keys are configured.

#### Scenario: Stubbed news makes no network call

- **WHEN** the Alpaca stub is enabled, Alpaca keys are configured, and a rebalance fetches headlines
- **THEN** no request SHALL be sent to the Alpaca News API and no headlines SHALL be attached

### Requirement: Side-by-side deployments on one host

The deployment SHALL allow several environments (e.g. QA and DEV) to run on the same host, each
from its own checkout of the repository with its own environment file, compose project, database
volume and network, so each environment can run a different version: every port the deployment publishes SHALL be configurable, with today's
values as defaults, and each environment file SHALL set its compose project name explicitly. An
example environment file for a DEV environment SHALL enable the Alpaca stub, contain no Alpaca
keys, name the environment `DEV`, set the compose project name `cadence-dev`, use different
published ports than the defaults, and document a separate low-budget AI key.

#### Scenario: Two projects on one host

- **WHEN** QA runs from its checkout with the default ports and DEV runs from a second checkout with
  the DEV example's ports
- **THEN** both SHALL run at the same time without port, volume or network conflicts

### Requirement: Account mode per user

The configured account mode and `ALPACA_ALLOW_LIVE` SHALL stay deployment-wide. The verified
account mode, the mismatch, and whether trading is enabled SHALL be determined per brokerage
account from that account's keys:

- the environment report and the header badge SHALL describe the signed-in user's own account;
- the trading guard SHALL check the account an order is placed on.

A user without Alpaca keys SHALL be reported with verified mode `unknown` and trading disabled
for the reason "missing Alpaca keys". With the mocked brokerage, every user's account SHALL be
`mock`.

#### Scenario: One user's live keys do not block another

- **WHEN** Bob's stored keys verify as live on a paper deployment, and Alice's verify as paper
- **THEN** Bob's orders SHALL be refused with the mismatch reason, Alice's orders SHALL be
  submitted, and each user's badge SHALL show their own state

#### Scenario: User without keys

- **WHEN** a user without Alpaca keys loads the application
- **THEN** the environment report SHALL show verified mode `unknown` and trading disabled with
  the reason "missing Alpaca keys"

### Requirement: No source auto-reload outside DEV

The backend SHALL restart on source changes only in an environment that explicitly enables
auto-reload, which the DEV example environment file SHALL do. QA and PRD SHALL run the backend
without auto-reload, so a change to files on the host cannot restart it while scheduled jobs or
orders are in flight.

#### Scenario: QA source file touched

- **WHEN** a source file in QA's checkout changes while the backend runs
- **THEN** the backend SHALL keep running the code it started with

#### Scenario: DEV keeps hot reload

- **WHEN** DEV's environment file enables auto-reload and a source file changes
- **THEN** the backend SHALL reload

### Requirement: Backtests availability in the environment status

The reported environment SHALL state whether backtests are enabled in this deployment, taken from
the `BACKTESTS_ENABLED` setting. The user interface SHALL rely on this value and SHALL NOT need a
setting of its own.

#### Scenario: QA with backtests

- **WHEN** a deployment has `BACKTESTS_ENABLED` set to `true`
- **THEN** its environment status SHALL report backtests as enabled

#### Scenario: Setting missing

- **WHEN** a deployment does not set `BACKTESTS_ENABLED`
- **THEN** its environment status SHALL report backtests as disabled

### Requirement: Rules-based portfolios availability in the environment status

The reported environment SHALL state whether this deployment offers rules-based portfolios: only when
`RULES_PORTFOLIOS_ENABLED` is on and the deployment trades paper money. The user interface SHALL rely on
this value and SHALL NOT need a setting of its own.

#### Scenario: QA with rules-based portfolios

- **WHEN** a paper-money deployment has `RULES_PORTFOLIOS_ENABLED` set to `true`
- **THEN** its environment status SHALL report rules-based portfolios as offered

#### Scenario: Production

- **WHEN** a live-money deployment has `RULES_PORTFOLIOS_ENABLED` set to `true` by mistake
- **THEN** its environment status SHALL report rules-based portfolios as not offered
