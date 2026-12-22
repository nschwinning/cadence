# observability Specification

## Purpose

Make Cadence's runtime behaviour reconstructable from its logs: a consistent, attributable log
format, the money-moving events and failures an operator needs, visible scheduled jobs, bounded
log storage, and an optional searchable log store per environment.

## Requirements

### Requirement: Application log format and level

The backend SHALL emit its own log lines and the web server's lines to standard output in one
format. Every line SHALL carry a timestamp, the level, the logger name and the message. The level
SHALL be set by configuration and SHALL default to INFO. The output SHALL be either human-readable
text or one JSON object per line, chosen by configuration.

#### Scenario: Informational lines are kept

- **WHEN** the backend runs with the default configuration and application code logs at INFO
- **THEN** the line SHALL appear on standard output with timestamp, level and logger name

#### Scenario: JSON output

- **WHEN** JSON output is configured
- **THEN** every line SHALL be a single JSON object with at least `time`, `level`, `logger` and
  `message` fields, and a logged traceback SHALL be part of that same object

#### Scenario: Level from configuration

- **WHEN** the log level is configured as WARNING
- **THEN** INFO lines SHALL NOT be emitted

### Requirement: Request context in log lines

Every log line written while the backend handles an HTTP request SHALL carry that request's id
and, once the user is authenticated, the user's identity-provider subject. The request id SHALL be
taken from an incoming `X-Request-ID` header when present, otherwise generated, and SHALL be
returned in the response's `X-Request-ID` header. Lines written outside a request SHALL carry
empty values for both.

#### Scenario: Lines of one request share an id

- **WHEN** an authenticated request causes several log lines
- **THEN** all of them SHALL carry the same request id and the user's subject

#### Scenario: Caller-supplied request id

- **WHEN** a request arrives with `X-Request-ID: abc123`
- **THEN** its log lines and its response header SHALL use `abc123`

### Requirement: No secrets or personal data in logs

Log lines SHALL NOT contain API keys, access or refresh tokens, identity-provider claims other
than the subject, email addresses, stored credentials, or LLM prompts and responses. Outside DEV,
database errors SHALL be logged without the statement's bound parameter values. The AI model
gateway SHALL be configured not to store prompts or caller key details in its spend logs.

#### Scenario: Database error outside DEV

- **WHEN** a database statement fails in QA or PRD and the error is logged
- **THEN** the log SHALL show the statement but not its parameter values

### Requirement: Health checks are not logged

Requests to the health endpoint SHALL NOT appear in the access log. All other requests SHALL.

#### Scenario: Container health check

- **WHEN** the container runtime calls the health endpoint every few seconds
- **THEN** no access-log line SHALL be written for those calls

### Requirement: Money-moving events are logged

The system SHALL write one INFO line for each of these events, carrying the identifiers needed to
attribute it:
- an order submitted to the broker: broker order id, client order id, side, quantity, symbol and
  status;
- a fill booked into a strategy bot: bot id, symbol, side, quantity, price, client order id and
  reason;
- a bot tick: counts of bots processed, skipped, flattened and failed, and orders reconciled.

The system SHALL write one WARNING line for each of these events:
- an order the broker rejected: owner kind, owner id, purpose, side, quantity, symbol and the
  broker's message;
- a sell refused by the long-only guard: owner kind, owner id, purpose, side, quantity and symbol.
  It SHALL be logged exactly once per refusal.
- a strategy bot stopped by its drawdown kill-switch: bot id, current value, peak value and the
  drawdown.

#### Scenario: Bot entry fill

- **WHEN** a strategy bot's buy of 5 AAPL fills at 190.00
- **THEN** one INFO line SHALL name the bot id, AAPL, buy, 5, 190.00, the client order id and the
  entry reason

#### Scenario: Broker rejection

- **WHEN** the broker rejects an AI portfolio's buy order
- **THEN** one WARNING line SHALL name the owner kind and id, the purpose, the order and the
  broker's message

#### Scenario: Long-only refusal is logged once

- **WHEN** a bot's exit is refused because the account holds less than the bot's quantity
- **THEN** exactly one WARNING line SHALL be written for that refusal

#### Scenario: Tick summary

- **WHEN** a bot tick finishes
- **THEN** one INFO line SHALL report the processed, skipped, flattened, failed and reconciled
  counts

### Requirement: Failures are logged with their cause

A failure the system handles in an AI-portfolio build, rebalance, close or stop-loss run, or in an
order the AI executor places, SHALL be logged with its traceback. A background job (AI-portfolio
run, recommendation run, indicator run) that ends with an unhandled error SHALL be logged at ERROR
with its traceback, in addition to the error recorded on the run. A failed price quote SHALL be
logged as a WARNING naming the symbol and the cause, at most once per symbol per minute. Losing
the connection to the broker SHALL be logged once as a WARNING when the outage starts and once as
INFO when the connection recovers, and a request answered with 503 because the broker is
unreachable SHALL be logged.

#### Scenario: Background job crash

- **WHEN** a recommendation run raises an unexpected error in its worker
- **THEN** an ERROR line with the traceback SHALL be logged, and the run SHALL still be marked
  failed with the error

#### Scenario: Quote failures during an outage

- **WHEN** quotes for AAPL fail on every dashboard refresh for five minutes
- **THEN** at most five WARNING lines SHALL be written for AAPL

#### Scenario: Broker outage opens and clears

- **WHEN** the broker becomes unreachable and later answers again
- **THEN** one WARNING SHALL mark the start and one INFO line SHALL mark the recovery

### Requirement: Operational signals

The system SHALL write one INFO line per LLM agent run with the agent, the model, the duration and
the outcome (succeeded, failed or timed out). It SHALL write one INFO line per notification
successfully sent, naming the notification kind.

#### Scenario: AI rebalance agent run

- **WHEN** the AI-portfolio agent finishes a rebalance decision after 42 seconds
- **THEN** one INFO line SHALL name the agent, the model, about 42 s and "succeeded"

### Requirement: Scheduled jobs are visible

Every scheduled job SHALL write a line when it starts and a line when it ends. Each line SHALL
carry a timestamp and the job's name. The end line SHALL state ok or FAIL, the HTTP status and the
duration. Every job SHALL have a time limit, and a job that exceeds it SHALL end as FAIL. These
lines SHALL appear in the scheduler container's log output.

#### Scenario: Failing job

- **WHEN** the daily snapshot job's request returns HTTP 500
- **THEN** the scheduler's log SHALL show a line with a timestamp, `snapshot`, FAIL and 500

#### Scenario: Hung job

- **WHEN** a bot tick request does not answer within its time limit
- **THEN** the job SHALL end as FAIL with the timeout recorded

### Requirement: Container log retention

Every service of the deployment SHALL rotate its container log by size and keep a bounded number
of files, so container logs cannot fill the host's disk.

#### Scenario: Busy service

- **WHEN** a service writes logs continuously for weeks
- **THEN** its container log files on the host SHALL stay within the configured size times the
  configured file count

### Requirement: Optional log store per environment

The deployment SHALL offer an opt-in log store that each environment can enable on its own. When
enabled, it SHALL collect the log output of every container of that environment, label each line
with the environment name, the service and, where the line carries one, the level, and keep the
lines searchable for 14 days. It SHALL provide a pre-configured dashboard showing errors by
service, scheduled-job outcomes and order events. It SHALL provide alert rules that fire on any
ERROR line and on a scheduled job that failed or did not run when due. It SHALL also keep each of
the environment's services' CPU and memory use for 14 days and provide a dashboard showing them
per service, including memory as a share of the service's memory limit. Its user interface SHALL be
reachable only from the host by default and SHALL require a login. When the store is not enabled,
the deployment SHALL run exactly as before. When the store is enabled but unavailable, the
application SHALL keep running.

#### Scenario: Enabling the store on QA

- **WHEN** QA is started with the log store enabled
- **THEN** QA's backend, scheduler and other service logs SHALL be searchable labelled
  `environment=QA` with their service name

#### Scenario: Two environments on one host

- **WHEN** DEV and QA both enable the store on the same host
- **THEN** each SHALL run its own store, and neither SHALL show the other's logs

#### Scenario: Store disabled

- **WHEN** an environment starts without enabling the store
- **THEN** no log-store service SHALL run and the application SHALL behave as before

#### Scenario: Error alert

- **WHEN** the backend logs an ERROR line while the store is enabled
- **THEN** the error alert SHALL fire within five minutes

#### Scenario: Level taken from the line's level field

- **WHEN** a line at INFO level contains the word ERROR in its message, such as a logged query
- **THEN** the line SHALL be labelled INFO and SHALL NOT trigger the error alert

#### Scenario: Log store's own errors

- **WHEN** the log store's own services log an error, such as a cancelled dashboard query
- **THEN** the error alert SHALL NOT fire, and the dashboard's error panels SHALL show only the
  application's services

#### Scenario: Resource use per service

- **WHEN** QA runs with the store enabled and another environment runs on the same host
- **THEN** QA's resource dashboard SHALL show CPU and memory for each of QA's services, and
  none of the other environment's containers

#### Scenario: Store just enabled

- **WHEN** the store is enabled and a daily job has not run yet since
- **THEN** the missing-job alert for that job SHALL NOT fire before the store has held scheduler
  lines for more than a day
