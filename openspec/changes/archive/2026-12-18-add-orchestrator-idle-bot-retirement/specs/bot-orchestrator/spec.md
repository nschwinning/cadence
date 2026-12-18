## ADDED Requirements

### Requirement: Idle-retirement threshold setting

Every orchestrator SHALL carry an **idle-retirement threshold** in whole days, from 0 to 365. When the deploy request does not give one, it SHALL default to 14. A threshold of 0 SHALL switch idle retirement off for that orchestrator. The system SHALL reject a deploy request whose threshold is negative, above 365 or not a whole number, and SHALL NOT create the orchestrator. Orchestrators that existed before this setting SHALL have a threshold of 14. The threshold SHALL be set when the orchestrator is deployed and SHALL NOT be changeable afterwards. The orchestrator's read representation and detail view SHALL show it, with 0 shown as off.

#### Scenario: Default threshold

- **WHEN** a client deploys an orchestrator without an idle-retirement threshold
- **THEN** the system SHALL create it with a threshold of 14 days

#### Scenario: Threshold out of range is rejected

- **WHEN** a client deploys an orchestrator with an idle-retirement threshold of -1 or 400
- **THEN** the system SHALL reject the request and SHALL NOT create an orchestrator

#### Scenario: Existing orchestrators get the default

- **WHEN** the release introducing this setting is deployed
- **THEN** every existing orchestrator SHALL have an idle-retirement threshold of 14 days

#### Scenario: Threshold shown as off

- **WHEN** a client views an orchestrator whose threshold is 0
- **THEN** the detail view SHALL show idle retirement as off

### Requirement: Idle bot retirement

A decision run that proceeds past its trading-day check SHALL retire the orchestrator's idle bots. Retirement SHALL happen after returned capital is settled and before the briefing is built, so the AI sees the result.

A bot is **idle** when all of these hold:
- it was deployed by the orchestrator;
- it is active;
- it holds no open positions;
- at least threshold days have passed since its **last activity**. Last activity is the time of its most recent recorded trade or, when it has never traded, the time it was created.

The system SHALL retire every idle bot. It SHALL stop the bot with stop reason **idle** and return the bot's cash to the orchestrator's free capital in the same run. The freed capital and the freed parallel-bot slot SHALL be reflected in the briefing and in the limits the AI's decision is validated against.

The system SHALL NOT retire a bot that holds an open position, whatever its trade history. When the threshold is 0 the system SHALL retire no bot.

Retirements SHALL be committed independently of the AI decision: a run whose AI call or decision application then fails SHALL keep its retirements.

Each retirement SHALL be recorded in the run's applied actions as a **retire** action, distinct from an AI stop. The action SHALL carry the bot, its preset, its tickers and the number of days since its last activity.

A run's outcome status SHALL be derived from the AI's decision only: retirements alone SHALL NOT turn a run into a partial or failed run.

The scheduled-run notification SHALL list retired bots separately from stopped and deployed bots. A run whose only change is retirements SHALL still notify. The daily P&L notification SHALL label bots stopped for idleness as idle.

#### Scenario: Idle bot is retired and its capital returned

- **WHEN** an orchestrator's threshold is 14 days, it has an active, flat bot whose last trade was 15 days ago, and a scheduled run proceeds
- **THEN** the system SHALL stop that bot with stop reason idle, credit its cash to the orchestrator's free capital, and build the briefing with the increased free capital and one more open slot

#### Scenario: Exactly at the threshold

- **WHEN** an active, flat bot's last activity is exactly 14 days before the run and the threshold is 14 days
- **THEN** the system SHALL retire it

#### Scenario: Bot with an open position is kept

- **WHEN** an active bot has not traded for 30 days but still holds a position, and the threshold is 14 days
- **THEN** the system SHALL NOT retire it

#### Scenario: Young bot that never traded is kept

- **WHEN** an active, flat bot was created 10 days ago, has never traded, and the threshold is 14 days
- **THEN** the system SHALL NOT retire it

#### Scenario: Rule switched off

- **WHEN** an orchestrator's threshold is 0
- **THEN** a run SHALL retire none of its bots

#### Scenario: Retirement survives an AI failure

- **WHEN** a run retires a bot and the AI call then fails
- **THEN** the bot SHALL stay stopped with its capital returned, the run SHALL be recorded as failed, and the retire action SHALL remain on the run

#### Scenario: Retirement is audited and notified

- **WHEN** a scheduled run retires one bot and the AI decides to make no changes
- **THEN** the run SHALL succeed, its applied actions SHALL contain one retire action naming the bot and its idle days, and the run notification SHALL list the bot as retired for idleness

#### Scenario: Skipped run retires nothing

- **WHEN** a run is skipped because it is not a trading day or the orchestrator is not active
- **THEN** the system SHALL retire no bot

### Requirement: Briefing shows each running bot's trading activity

The decision briefing's entry for each active bot SHALL include, in addition to its existing figures, its **total number of fills** and the **whole days since its last activity** (its most recent trade, or its creation when it never traded). The AI's instructions SHALL tell it to consider stopping a bot that has stopped trading for a long time relative to its strategy's normal pace, and SHALL state that bots idle for the orchestrator's threshold are retired automatically. A change to the briefing or instructions SHALL bump the recorded prompt version.

#### Scenario: Bot activity in the briefing

- **WHEN** a briefing is built for an orchestrator with an active bot that has made 6 fills, the last one 9 days ago
- **THEN** the bot's entry SHALL report 6 total trades and 9 days since its last trade

#### Scenario: Bot that never traded

- **WHEN** a briefing is built for an active bot created 3 days ago that has never traded
- **THEN** the bot's entry SHALL report 0 total trades and 3 days since its last trade
