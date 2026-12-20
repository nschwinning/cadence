## Why

A pre-PRD log review found that Cadence's logs cannot support running real money. The backend never
configures Python logging, so every `cadence.*` INFO line is dropped and warnings print with no
time, level or source. Scheduled-job failures are invisible. Container logs grow without bound on
the Pi's SD card. Several failure paths lose their traceback or are not logged at all. The review
also found one correctness bug hiding behind the missing logs: any Alpaca error on an order lookup
reads as "order not found", so reconciliation can close the record of an order that really executed.

## What Changes

- **Application logging**: one logging setup at backend start-up. Root level from `LOG_LEVEL`
  (default INFO). Every line carries time, level, logger, request id and user id (the OIDC
  subject, never email or claims). Text or JSON output. Uvicorn's access log is kept, without
  `GET /health`. The database engine hides bound parameters outside DEV.
- **Order lookups** (correctness fix): order and position lookups treat only HTTP 404 as "not
  found". Any other broker error is raised, so reconciliation and settling leave the record for a
  later pass instead of closing it.
- **Money-path events**: log broker submissions with order id, client order id and status;
  rejections and long-only refusals with owner and purpose, once; bot fills; the drawdown
  kill-switch; and one summary line per bot tick.
- **Failures with tracebacks**: AI build, rebalance, close and stop-loss handlers and the executor
  log tracebacks. Crashed background jobs (AI runs, recommendations, indicators) are logged.
  Recommendation-run failures are logged. Quote failures are logged as rate-limited warnings.
  Alpaca outages are logged when they open and clear.
- **Rejected bot entry**: a broker rejection of a bot's entry no longer fails the whole bot. It
  becomes a no-op recorded in the decision log as `rejected`.
- **Job visibility**: the cron container runs every job through one wrapper. The wrapper logs job
  name, start, outcome, HTTP status and duration, and applies a time limit to every job.
- **Operational signals**: one INFO line per LLM run (agent, model, duration, outcome) and per
  successful notification. LiteLLM is pinned not to store prompts or key details in spend logs.
- **Container logs**: every service gets json-file log rotation.
- **Runtime**: the backend runs without `--reload` except in DEV.
- **Log aggregation (optional)**: a `logging` compose profile adds Grafana Loki, Grafana Alloy and
  Grafana. Each environment opts in with its own instance. Logs are labelled by environment,
  service and level, kept for 14 days, and come with a provisioned data source, a starter
  dashboard and alert rules (errors, missed scheduled jobs). Grafana binds to 127.0.0.1 by default.

## Capabilities

### New Capabilities

- `observability`: application log format and context, what must be logged on money paths and
  failures, scheduled-job visibility, container log retention, and the optional Loki/Grafana log
  stack.

### Modified Capabilities

- `order-journal`: reconciliation and settling distinguish "broker has no such order" from "lookup
  failed". A failed lookup leaves the record untouched for a later pass.
- `strategy-bots`: a broker rejection of a bot entry is a recorded no-op for that symbol, not a
  failure of the bot's tick.
- `deployment-environment`: the backend runs without source auto-reload in QA and PRD.

## Impact

- **Backend**:
  - new `cadence/logging_config.py` and request-context middleware
  - `api/app.py`, `database.py`, `config.py`
  - `broker/alpaca.py`, `orders/gateway.py`, `orders/reconcile.py`
  - `strategy_bots/{engine,service,constants}.py`
  - `ai_portfolio/{flows/*,executor,stop_loss,background}.py`
  - `recommendations/{service,background}.py`, `technical_indicators/background.py`
  - the agents' run sites, `notify/`
- **Frontend**: one outcome label (`rejected`) in the bot decision panel.
- **Infra**:
  - `docker-compose.yml`: logging anchor, cron wrapper, `--reload` switch, `logging` profile
  - new `observability/` directory (Loki, Alloy, Grafana provisioning)
  - `litellm/config.yaml`, `.env` examples
  - `docs/environments.md`
- **No migration, no API shape change.**
- **New images** (ARM64, pinned): `grafana/loki`, `grafana/alloy`, `grafana/grafana`.
- **Release**: ships on `release/2026.17.2`, together with `fix-bot-bar-history-and-log-decisions`.
