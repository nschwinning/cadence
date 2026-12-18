## Context

A bot orchestrator (`backend/src/cadence/bot_orchestrator/`) owns a capital pool. On its cadence it runs an AI decision that may stop and deploy strategy bots.

How a run works today, in `runs.execute_run` (runs.py:419):
1. Trading-day check.
2. `service.settle_returned_capital`.
3. `build_briefing`.
4. `agent.decide`.
5. `validate_decision` plus `_apply`, inside one nested transaction.

Supporting pieces:
- Stopping a bot goes through `strategy_bots.service.stop_bot_session(db, id, reason=...)`. It only sets status, `stop_reason` and `stopped_at`; the next market tick's flatten pass sells any positions.
- `settle_returned_capital` (service.py:266) credits a stopped, flat bot's `cash` to `free_capital` exactly once, under a row lock.
- The briefing's `running_bot_row` (briefing.py:247) shows `days_active`, `closed_trades` (round trips) and similar figures. It has no last-trade time.
- `BotTrade` has the index `(bot_session_id, created_at)`, so finding each bot's last trade is cheap.
- `BotSession.total_trades` is the running fill counter.

In QA, four orchestrator bots sat with zero trades for weeks, and the AI never stopped them. Its instructions say "Doing nothing is often right. Do not churn".

## Goals / Non-Goals

**Goals:**
- Bots that never trade stop occupying capital and slots, through a deterministic, auditable rule the user controls per orchestrator.
- Freed capital and slots are usable by the AI in the same run.
- The AI can see trading activity, so it can act before the hard threshold.

**Non-Goals:**
- Retiring bots that hold positions. Exiting positions is the strategy's job, and the engine owns TP/SL and drawdown.
- Changing the threshold after deploy. The only post-deploy edit is the model. Making settings editable is a separate change.
- Running the idle check outside decision runs, for example in the daily snapshot job.
- Deploying the orchestrator's unallocated capital. Idle `free_capital` is a separate AI-behaviour question.
- Idle rules for manually built bots.

## Decisions

### 1. Deterministic rule before the briefing, not inside `_apply`

- **Function:** a new `service.retire_idle_bots(db, orchestrator, *, now) -> list[dict]`.
  - It reads active bots via `orchestrator_bots`/an equivalent query.
  - It filters `not bot.positions`.
  - It computes `last_activity = max(bot.created_at, max(BotTrade.created_at))` with one grouped query over the orchestrator's active bot ids, using `func.max` grouped by `bot_session_id`.
  - It treats a bot as idle when `(now - last_activity).days >= idle_retire_days`, and only when `idle_retire_days > 0`.
  - For each idle bot it calls `stop_bot_session(..., reason=StopReason.IDLE)`, then calls `settle_returned_capital` once.
  - It returns `retire` action dicts: `{kind: "retire", bot_id, bot_name, preset_key, tickers, idle_days, reason: "no trades for N days"}`.
- **Where it runs:** `execute_run` calls it right after the existing settle step and **commits** before building the briefing.
- **Why before the briefing:** `decision_state`/`limit_block` then naturally reflect the freed capital and slot, so no extra plumbing is needed.
- **Why commit separately:** the AI-decision block rolls everything back on an unexpected error (`db.rollback()` in the `except Exception` path). Retirements are deterministic and independent of the AI, so they must survive a failed AI call.
- **Merging into the audit:** the returned actions are kept in a local list and prepended to `run.applied` on every exit path after the retire step, including both failure paths.
- **Alternative considered:** retiring inside `_apply` as extra stops. This was rejected because it runs after the AI decided against stale limits, and it would be rolled back with the AI's actions.

### 2. Measuring idleness

- Last activity is `max(last BotTrade.created_at, BotSession.created_at)`. A brand-new bot gets the full threshold before it can be retired.
- Every recorded `BotTrade` counts, buy or sell. Refused orders are not recorded as `BotTrade` fills, so they don't count as activity.
- Days are whole elapsed days (`timedelta.days`), so "exactly N days" retires.
- Using `bot_value_points`/ticks as activity was rejected: a bot that ticks but never trades is exactly the target.

### 3. A separate `retire` action kind and a new `StopReason.IDLE`

- AI stops carry the AI's reason; retirements carry the rule's reason. A distinct kind keeps the run history, notifications and the AI's own "recent decisions" context unambiguous.
- `StopReason.IDLE = "idle"` is free text in `bot_sessions.stop_reason`, so no enum migration is needed.
- `_outcome` keeps its current inputs (the AI decision plus applied and rejected). It must count only AI actions:
  - pass the AI's applied list, before retirements are merged;
  - otherwise a run where every AI action was rejected would be reported as partial.
- `_notify_summary` adds a "Retired (idle): …" part.
- `daily._STOP_REASON_LABELS` gains `idle: "idle"`.
- The run-history API returns `applied` as raw JSON, so no schema change is needed beyond the TS union `kind: 'stop' | 'deploy' | 'retire'`.

### 4. Setting storage and validation

- A new column `bot_orchestrators.idle_retire_days INTEGER NOT NULL server_default '14'`.
- `constants.py`: `DEFAULT_IDLE_RETIRE_DAYS = 14`, `MAX_IDLE_RETIRE_DAYS = 365`.
- `create_orchestrator` validates the range and raises the existing validation error type, which the router maps to 422 like the other settings.
- The request schema field is `idle_retire_days: int = 14` with `ge=0, le=365`.
- `BotOrchestratorRead` and `BotOrchestratorSummaryRead` gain the field (both mirror `max_tickers_per_bot`).

### 5. Briefing and prompt

- `running_bot_row` gains `total_trades` (`bot.total_trades`) and `days_since_last_trade`.
- The last-trade times are passed in from the caller via one grouped query, so the per-bot loop doesn't run N queries. The same helper is shared with `retire_idle_bots`.
- The instructions gain one guideline: consider stopping a bot that has gone long without trading relative to its strategy's pace, because idle capital earns nothing; bots idle for the orchestrator's threshold are retired automatically.
- The briefing's limits block gains `idle_retire_days`.
- `ORCHESTRATOR_PROMPT_VERSION` goes from 3 to 4.

### 6. Frontend

- **Deploy form** (`DeployOrchestratorCard.tsx`): a "Retire idle bots after (days)" number field, default 14, valid 0–365, hint "0 = never". It is sent as `idle_retire_days` and joins the existing validity gate.
- **Detail page:** a `Fact` row "Idle retirement" showing "after 14 days" or "off".
- **Run history:** `describeAction` renders `retire` as "Retired (idle) {preset} on {tickers} — no trades for N days".
- **Bot page:** `BotSessionPage.stopReasonInfo` gains `orchestrator` and `idle` labels. The `orchestrator` label is currently missing, so those bots show "reason not recorded". This is a small adjacent fix in the same function.

## Risks / Trade-offs

- **A slow strategy retired too early:** a bot retired after 14 days might have traded on day 20. Mitigations: the threshold is per orchestrator, 0 turns the rule off, and the default sits well above the typical entry frequency of the course presets.
- **Weekly and monthly cadences:** the check runs only on decision runs, so a monthly orchestrator can keep an idle bot up to about threshold + 30 days. This is accepted; noted as a non-goal.
- **Concurrency with the tick's settle:** `settle_returned_capital` already locks the orchestrator row and is idempotent, so calling it from the retire step is safe.
- **Migration ordering:** `add-rebalance-churn-control` was applied first and added `e6a8c0d2f4b5` (on `d5f7b9c1e3a4`). This change's revision `f1b3d5e7a9c2` therefore revises `e6a8c0d2f4b5`, so Alembic keeps a single head.

## Migration Plan

1. Add the Alembic revision: `add_column bot_orchestrators.idle_retire_days INTEGER NOT NULL server_default '14'`. Downgrade drops the column.
2. Verify upgrade → downgrade → upgrade on a scratch database, never the dev `cadence` DB.
3. Rollback: downgrade the revision. Bots already stopped with reason `idle` keep that text; older code shows it as "reason not recorded", which is harmless.

## Open Questions

None. Assumptions recorded:
- The threshold can only be set at deploy time.
- The valid range is 0–365.
- Every recorded fill counts as activity.
