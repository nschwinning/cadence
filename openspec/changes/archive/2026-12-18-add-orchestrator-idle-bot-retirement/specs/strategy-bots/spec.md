## ADDED Requirements

### Requirement: Idle stop reason

There SHALL be a fourth **stop reason**, **idle**, besides manual, drawdown kill-switch and orchestrator. It is recorded when a bot orchestrator retires one of its bots for not trading (see the bot-orchestrator capability). A bot stopped for idleness SHALL behave like any other stopped bot: it ends up flat, its stop time is recorded, and it can be archived.

A bot's detail view SHALL label its stop reason in plain words:
- "Stopped manually" for manual;
- "Stopped by the drawdown kill-switch" for the kill-switch;
- "Stopped by its orchestrator" for orchestrator;
- "Retired by its orchestrator (no trades)" for idle;
- a neutral "reason not recorded" label only when no reason is recorded.

#### Scenario: Idle stop recorded

- **WHEN** an orchestrator retires an idle bot
- **THEN** the bot's stop reason SHALL be idle and its stop time SHALL be recorded

#### Scenario: Idle stop labelled

- **WHEN** a client views a bot whose stop reason is idle
- **THEN** the view SHALL show "Retired by its orchestrator (no trades)"

#### Scenario: Orchestrator stop labelled

- **WHEN** a client views a bot whose stop reason is orchestrator
- **THEN** the view SHALL show "Stopped by its orchestrator" rather than "reason not recorded"
