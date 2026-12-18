## 1. Setting and migration

- [x] 1.1 Add `StopReason.IDLE = "idle"` to `strategy_bots/constants.py`. Update the docstring.
- [x] 1.2 Add `DEFAULT_IDLE_RETIRE_DAYS = 14` and `MAX_IDLE_RETIRE_DAYS = 365` to `bot_orchestrator/constants.py`.
- [x] 1.3 Add `idle_retire_days: Mapped[int]` (Integer, not null, `server_default="14"`) to `BotOrchestrator`.
- [x] 1.4 Add an Alembic revision that adds and drops `bot_orchestrators.idle_retire_days`.
  - Make `down_revision` the current single head. If another change added a migration first, re-base onto it. (Done: `f1b3d5e7a9c2` revises churn-control's `e6a8c0d2f4b5`.)
  - Verify upgrade → downgrade → upgrade on a scratch DB, then drop it. Never use the dev `cadence` DB.
- [x] 1.5 `create_orchestrator` takes `idle_retire_days` (default 14) and validates it as a whole number from 0 to 365 with the existing validation error.
- [x] 1.6 Schemas and router:
  - `BotOrchestratorCreateRequest.idle_retire_days: int = 14` (0–365).
  - The read and summary schemas gain the field.
  - The router passes it through.

## 2. Idle retirement rule

- [x] 2.1 Add a helper that returns the last `BotTrade.created_at` per bot id in one grouped query, plus `last_activity`/`days_since_last_activity` (max with `BotSession.created_at`, whole days).
- [x] 2.2 Add `service.retire_idle_bots(db, orchestrator, *, now) -> list[dict]`.
  - It does nothing when the threshold is 0.
  - It retires only active, flat bots whose idle days are at least the threshold.
  - Each retired bot is stopped with `StopReason.IDLE`.
  - It calls `settle_returned_capital` and returns `retire` action dicts (bot_id, bot_name, preset_key, tickers, idle_days, reason).
- [x] 2.3 `execute_run`:
  - Call `retire_idle_bots` after the existing settle and `db.commit()` before `build_briefing`.
  - Merge the retire actions in front of `run.applied` on the success path and on both failure paths.
- [x] 2.4 `_outcome` judges only the AI's applied and rejected actions, so retirements never make a run partial or failed.
- [x] 2.5 Notifications:
  - `_notify_summary` adds "Retired (idle): …".
  - A run with only retirements notifies its changes instead of "No changes today."
  - `_describe` handles `retire`.
- [x] 2.6 Add `idle: "idle"` to `daily._STOP_REASON_LABELS`.

## 3. Briefing and prompt

- [x] 3.1 `running_bot_row` gains `total_trades` and `days_since_last_trade`. Last-trade times come from the 2.1 helper and are fetched once per briefing.
- [x] 3.2 `limit_block` gains `idle_retire_days`.
- [x] 3.3 Add the idle-bot guideline to the agent instructions and bump `ORCHESTRATOR_PROMPT_VERSION` from 3 to 4.

## 4. Frontend

- [x] 4.1 `types/api.ts`:
  - Orchestrator read, summary and create types gain `idle_retire_days`.
  - `OrchestratorAction.kind` adds `'retire'` and an optional `idle_days`.
- [x] 4.2 `DeployOrchestratorCard.tsx`:
  - Add a "Retire idle bots after (days)" field (default 14, 0–365, hint "0 = never").
  - Include it in the validity gate and the payload.
- [x] 4.3 `OrchestratorDetailPage.tsx`:
  - Add an "Idle retirement" fact ("after N days" / "off").
  - `describeAction` renders `retire` as "Retired (idle) … — no trades for N days".
- [x] 4.4 `BotSessionPage.stopReasonInfo` gains labels for `orchestrator` ("Stopped by its orchestrator") and `idle` ("Retired by its orchestrator (no trades)").

## 5. Tests

- [x] 5.1 Service tests for `retire_idle_bots`:
  - retired at exactly N days and above it;
  - not retired at N-1 days;
  - a bot with an open position is never retired;
  - a young bot that never traded is not retired;
  - threshold 0 retires nothing;
  - other orchestrators' bots and manual bots are untouched;
  - cash is credited to `free_capital` exactly once.
- [x] 5.2 Run tests:
  - retirement happens before the briefing (briefing free capital and open slots reflect it);
  - retire actions are recorded on success;
  - retire actions are kept when the AI call fails and when an unexpected error occurs;
  - `_outcome` ignores retirements;
  - skipped runs retire nothing;
  - the scheduled notification lists retired bots;
  - the daily push labels idle stops.
- [x] 5.3 Briefing tests:
  - `total_trades` and `days_since_last_trade`, with and without trades;
  - `idle_retire_days` in the limits block;
  - the prompt version is bumped.
- [x] 5.4 API tests:
  - create defaults to 14;
  - -1, 366 and a non-integer give 422;
  - the value round-trips in the read and summary schemas.
- [x] 5.5 Frontend tests:
  - deploy form default, validation and payload;
  - detail fact "after 14 days"/"off";
  - run history renders a retire action;
  - bot page labels for `idle` and `orchestrator`.
- [x] 5.6 Gates:
  - backend: `uv run ruff check . && uv run mypy src/cadence && uv run pytest`, with `TEST_DATABASE_URL` on the 5436 test DB; drop `cadence_test` after the model change;
  - frontend: `npx vitest run` and `npx tsc -p tsconfig.app.json --noEmit`;
  - do not run prettier.
