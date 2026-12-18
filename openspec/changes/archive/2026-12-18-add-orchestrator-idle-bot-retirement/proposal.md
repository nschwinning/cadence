## Why

The 2026-12-18 QA analysis found four orchestrator-deployed bots that had made zero trades for weeks, tying up about $7.5k of the pool while the orchestrator's AI left them running. Its instructions push it toward inaction ("Doing nothing is often right. Do not churn"), and its briefing shows each bot's days active and closed round trips but not when the bot last traded. So an idle bot looks the same as a patient one. Capital tied up in a bot that never trades only drags the orchestrator's return, and it takes a parallel-bot slot that a better-suited bot could use.

## What Changes

- **New per-orchestrator setting `idle_retire_days`:** the number of days without a trade after which a bot counts as idle.
  - Default 14. 0 switches the rule off.
  - Set on the deploy form and shown on the orchestrator detail page.
  - Existing orchestrators get 14 through the migration.
- **Deterministic idle retirement at the start of every decision run:** this happens after the existing capital settlement and before the briefing is built.
  - A bot is idle when it is active and has no open positions.
  - It must also have had no trade for at least `idle_retire_days` days. The clock starts at its last trade, or at its creation if it never traded.
  - The rule stops idle bots with a new stop reason **idle** and returns their cash to the pool right away. The AI therefore sees the freed capital and slots in the same run.
  - A bot holding positions is never retired by this rule.
- **Audit and notifications:**
  - Retirements are recorded in the run's applied actions as their own `retire` kind, separate from the AI's stops.
  - The scheduled-run push lists them ("Retired (idle): …").
  - The daily P&L push labels bots stopped for idleness "idle".
- **Tell the AI:**
  - Each running bot in the briefing gains `days_since_last_trade` and `total_trades`.
  - The instructions get guidance on bots that have stopped trading.
  - `ORCHESTRATOR_PROMPT_VERSION` is bumped.
- **Frontend:**
  - The deploy form gains the setting, and the detail page shows it.
  - Run history shows retirements as "Retired (idle) …".
  - The bot page gains labels for the idle stop reason and for the existing orchestrator stop reason, which it currently shows as "reason not recorded".

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `bot-orchestrator`: adds requirements for the idle-retirement setting, the idle-retirement rule and its audit and notifications, and the bot-activity fields in the decision briefing.
- `strategy-bots`: adds a requirement for the idle stop reason and how a bot's stop reason is labelled on its page.

## Impact

- **Backend:**
  - `bot_orchestrator/models.py`: new column `idle_retire_days`.
  - `constants.py`: default and bounds.
  - `service.py`: `create_orchestrator` validation, plus a new `retire_idle_bots`.
  - `runs.py`: `execute_run` gains the retire step; `_outcome` and `_notify_summary` change.
  - `briefing.py`: `running_bot_row` gains the new fields.
  - `agent.py`: instructions and prompt version.
  - `daily.py`: stop-reason label.
  - `strategy_bots/constants.py`: `StopReason.IDLE`.
  - `api/schemas.py`: the create request and read schemas gain the setting.
  - `api/routers/bot_orchestrators.py`: passes the setting through.
- **Migration:** one new Alembic revision adding `bot_orchestrators.idle_retire_days INTEGER NOT NULL DEFAULT 14`. It is additive and reversible.
- **Frontend:**
  - `types/api.ts`.
  - `pages/orchestrators/DeployOrchestratorCard.tsx`.
  - `pages/orchestrators/OrchestratorDetailPage.tsx`: the fact row and `describeAction`.
  - `pages/bots/BotSessionPage.tsx`: `stopReasonInfo`.
- **No new endpoint.** The AI cost per run is unchanged, apart from slightly longer bot rows in the briefing.
