## 1. Prerequisites

- [x] 1.1 Confirm work happens on `release/2026.17.2` alongside the applied `fix-bot-bar-history-and-log-decisions` (its `DecisionOutcome` enum and decision-log panel exist in the working tree); note that change must be archived before this one is synced

## 2. Logging configuration and request context

- [x] 2.1 Add `LOG_LEVEL` (default `INFO`) and `LOG_FORMAT` (`text`|`json`, default `text`) to `Settings` in `cadence/config.py`; verify a settings unit test reads both from env and rejects an unknown format
- [x] 2.2 Create `cadence/logging_config.py` with `configure_logging(settings)`, `ContextFilter`, `HealthCheckFilter` and a JSON formatter (`time`, `level`, `logger`, `message`, `request_id`, `user`, `exc`); verify unit tests: INFO from a `cadence.*` logger reaches the handler, WARNING level suppresses INFO, JSON output is one parseable object per line including the traceback, `/health` access records are dropped and others kept
- [x] 2.3 Add the request-context contextvar + mutable `RequestContext` holder and a pure ASGI middleware (`X-Request-ID` honoured when ≤64 chars of `[A-Za-z0-9._-]`, else generated; echoed on the response); verify tests: caller id `abc123` appears on log records and the response header, an invalid id is replaced, lines outside a request carry empty values
- [x] 2.4 Call `configure_logging` first in `create_app()` and register the middleware; set `ctx.user = user.sub` in `auth.authorize`; verify a TestClient test that an authenticated request's log lines carry the same request id and the user's subject (and no email/claims)
- [x] 2.5 Wrap background submits in `ai_portfolio`, `recommendations` and `technical_indicators` `background.py` with `contextvars.copy_context().run`; verify a test that a background job's log line carries the triggering request id

## 3. Broker lookup correctness (404 vs other errors)

- [x] 3.1 Add `status_code: int | None = None` to `BrokerError` and set it in `AlpacaBroker._request` from the HTTP response; verify a unit test that a mocked 429 raises `OrderError` with `status_code == 429`
- [x] 3.2 Make `get_order`, `get_order_by_client_id` and `get_position` return `None` only on 404 and re-raise otherwise; `cancel_order` logs a WARNING with order id and status; verify parametrized tests 404 → None, 429/500/401 → raises
- [x] 3.3 Grep every caller of the three lookups; ensure reconcile and settle in `orders/reconcile.py` catch `BrokerError` and leave the record unchanged with a WARNING naming the client order id (add handling to the settle path if missing); verify tests: 429 during reconcile leaves the row unbooked/unresolved and logs, 500 during settle leaves the row unsettled (not NOT_FOUND), genuine 404 still closes the record out

## 4. Money-moving events and failure logging

- [x] 4.1 Extend the submit INFO line in `AlpacaBroker.submit_order` with order id, client order id and status; verify with a `caplog` test
- [x] 4.2 In `OrderGateway`, log a WARNING on broker rejection (owner kind/id, purpose, side, qty, symbol, message) before re-raising, and add owner/side/qty/symbol to the long-only refusal warning; remove the duplicate warning in `strategy_bots/engine.py`; verify tests: one rejection WARNING with owner fields, exactly one WARNING per long-only refusal
- [x] 4.3 Log INFO on bot fills in `book_entry_fill`/`book_exit_fill`, WARNING on the drawdown kill-switch, an INFO tick summary at the end of `run_tick`, and demote the "unresolved order" line to DEBUG; verify `caplog` tests for each
- [x] 4.4 Replace `logger.error(..., exc)` with `logger.exception(...)` at the 8 sites in `ai_portfolio` flows (build/rebalance/close), `stop_loss.py` (×2) and `executor.py` (×3); verify `grep -n "logger.error" backend/src/cadence/ai_portfolio` shows no remaining exception-swallowing sites and one test asserts `exc_info` is present
- [x] 4.5 Submit background jobs through `submit_logged` (logs unhandled worker exceptions at ERROR with traceback) in the three `background.py` files, and a module logger + `logger.exception` in `recommendations/service.py` (~line 210); verify a test that a crashing recommendation run logs ERROR with traceback and the run is still marked failed
- [x] 4.6 Add a rate-limited `_warn_quote(symbol, exc)` (once per symbol per 60 s, monotonic clock) used by the Alpaca quote paths; verify a test with a patched clock: repeated failures within 60 s log once, after 60 s log again, different symbols log independently
- [x] 4.7 Log a WARNING when the broker outage opens and INFO when it clears (on transition only) and log path + message in the `ConnectionError` 503 handler in `api/app.py`; verify tests for one open line, one clear line, and the 503 log
- [x] 4.8 Add a `log_agent_run(agent, model)` context manager in `agents/gateway.py` logging agent, model, duration and succeeded/failed/timed out, and wrap the five `Runner.run` sites; verify unit tests for the success, failure and timeout outcomes
- [x] 4.9 Log INFO with the notification title after a successful Pushover send in `notify/pushover.py`; verify with a `caplog` test

## 5. Bot entry rejection outcome

- [x] 5.1 Add `DecisionOutcome.REJECTED = "rejected"`, an optional `message` on `EngineOutcome`, catch `OrderError` (not `ConnectionError`) in `ExecutionEngine.enter` and use the message as the decision reason in `_tick_session`; verify tests: a rejected AAPL entry with a second symbol records `rejected` with the broker message, the other symbol enters, the bot is not counted failed, and a `ConnectionError` still fails the bot
- [x] 5.2 Add `'rejected'` to the frontend `BotDecisionOutcome` type and the "Rejected" label in `OUTCOME_LABELS` on `BotSessionPage.tsx`; verify a vitest case renders "Rejected" for that outcome and `npx tsc -p tsconfig.app.json --noEmit` is clean

## 6. Data hygiene

- [x] 6.1 Pass `hide_parameters` to `create_engine` when `CADENCE_ENVIRONMENT` is not DEV; verify a unit test that the engine hides parameters for QA and shows them for DEV
- [ ] 6.2 Set `store_prompts_in_spend_logs: false` and `redact_user_api_key_info: true` in `litellm/config.yaml` after checking the key names for the pinned LiteLLM version; verify the LiteLLM container starts healthy on the DEV stack

## 7. Compose, cron and runtime

- [x] 7.1 Add `cron/entrypoint.sh` (job table, crontab generation, `exec crond -f -l 8`) and `cron/job.sh` (start/ok/FAIL lines with status and duration to `/proc/1/fd/1`, `--max-time`, `X-Request-ID: cron-<name>-<epoch>`, `status=timeout` on curl exit 28), and switch the `cron` service to mount and run them; verify `sh -n` on both scripts and, on the DEV stack, that `docker compose logs cron` shows start and ok lines for a manually triggered job
- [x] 7.2 Add the `x-logging` anchor (json-file, 10m × 3) and apply it to every service; verify `docker compose config` shows the logging block on each service
- [ ] 7.3 Make `--reload` conditional on `BACKEND_RELOAD=true` and `exec` uvicorn; set it in `.env.dev.example`, document it off in `.env.example`; verify `docker compose config` renders the command and, on the DEV stack, that the backend still hot-reloads

## 8. Loki log store profile

- [x] 8.1 Add `observability/loki.yaml` (single binary, filesystem, tsdb v13, 336h retention via compactor) and the `loki` service under `profiles: ["logging"]` with the `lokidata` volume, memory limit and a pinned arm64-capable image; verify `docker compose --profile logging config` is valid
- [x] 8.2 Add `observability/config.alloy` (docker discovery filtered by compose project, labels environment/service/level, JSON parsing, cron job/result extraction) and the `alloy` service with the read-only docker socket; verify on the DEV stack that backend and cron lines appear in Loki labelled with the environment and service
- [x] 8.3 Add the `grafana` service (127.0.0.1-bound port, required admin password, no anonymous access) with provisioning for the Loki data source, the "Cadence logs" dashboard and alert rules (any ERROR, cron FAIL, 26h absence of daily jobs with weekend mute timing, Pushover contact point); verify on the DEV stack that Grafana requires login, the dashboard loads, and a forced ERROR line fires the error alert within 5 minutes
- [x] 8.4 Add `LOG_LEVEL`, `LOG_FORMAT`, `BACKEND_RELOAD`, `GRAFANA_PORT` and `GF_SECURITY_ADMIN_PASSWORD` to `.env.example` and `.env.dev.example` (DEV port 3001); verify starting without `--profile logging` runs no log-store containers
- [x] 8.5 Tear down the DEV verification stack and its containers/volumes created for the check; verify `docker ps` shows none of them running

## 9. Documentation

- [x] 9.1 Update `docs/environments.md` with log settings, enabling the `logging` profile per environment, the SSH tunnel to Grafana, the Pi RAM note, and `LOG_FORMAT=json` with the profile; verify the PRD-readiness checklist references it

## 10. Gates

- [x] 10.1 Backend: `cd backend && uv run ruff check . && uv run mypy src/cadence && uv run pytest` all green
- [x] 10.2 Frontend: `npx vitest run` and `npx tsc -p tsconfig.app.json --noEmit` green
- [x] 10.3 `docker compose config` and `docker compose --profile logging config` both validate, and `openspec validate harden-logging-for-prd` passes
