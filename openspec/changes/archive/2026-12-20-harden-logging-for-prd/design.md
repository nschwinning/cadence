## Context

The pre-PRD log review (2026-12-20) found the following:
- **Python logging is never configured.** Uvicorn's default config sets up only the `uvicorn*`
  loggers. The root logger has no handler, so `cadence.*` INFO is dropped and WARNING and above go
  to Python's last-resort handler as bare messages. This was reproduced locally.
- **The cron container hides job outcomes.** It generates 14 near-identical `curl … >/dev/null`
  scripts inline in `docker-compose.yml`. Job output never reaches `docker logs`, and only two
  jobs have a time limit.
- **No log rotation.** No service sets a `logging:` block, so json-file logs are unbounded on
  the Pi's SD card.
- **The backend runs `uvicorn --reload` everywhere.**
- **Order lookups misread errors.** In `AlpacaBroker`, `get_order`, `get_order_by_client_id`
  and `get_position` catch `OrderError` and return `None`. `_request` raises `OrderError` for
  every HTTP error status, so a 429 or 500 reads as "no such order". `orders/reconcile.py` then
  marks the record NOT_SUBMITTED (reconcile) or NOT_FOUND (settle).
- **Bot entries have no rejection handling.** `ExecutionEngine.enter` has no handler for
  `OrderError`, so a rejected entry aborts the whole bot's tick (rolled back, counted as failed,
  WARNING with traceback every tick).

Constraints:
- QA and DEV share one Raspberry Pi (ARM64, limited RAM, SD card). PRD may get its own host.
- **User decisions:**
  - The log stack is Grafana Loki + Grafana Alloy + Grafana.
  - It is deployed as an optional compose profile in the main `docker-compose.yml`, one
    instance per environment.
- This change ships on `release/2026.17.2`, together with the bot decision log
  (`fix-bot-bar-history-and-log-decisions`). This change adds an outcome to that log, so that
  change must be archived and synced before this one is synced.

## Goals / Non-Goals

**Goals:**
- Every line is attributable: time, level, logger, request id, user subject, environment.
- Money-moving events and failures are visible.
- Scheduled jobs report their outcome.
- Logs cannot fill the disk.
- Logs are searchable and alerting in an environment that opts in.
- Fix the lookup-error misclassification.

**Non-Goals:**
- Metrics or traces (Prometheus, OpenTelemetry).
- Shipping logs off-host.
- Keycloak SSO for Grafana. That is recorded as a follow-up; Grafana uses its own admin login.
- Keycloak event or audit logging.
- Rewriting existing log messages beyond the listed sites.
- Per-session attribution of every AI-executor line.

## Decisions

### 1. Logging setup in the app, not a uvicorn `--log-config` file

New module `cadence/logging_config.py` with `configure_logging(settings)`. It is called first
thing in `create_app()`, so it applies under uvicorn, under the test client and under scripts
that import the app.

It runs `logging.config.dictConfig` with `disable_existing_loggers=False`:
- one stdout `StreamHandler`, with a `ContextFilter` and the formatter selected by `LOG_FORMAT`
  (`text` default, `json`);
- root at `LOG_LEVEL` (default `INFO`);
- `uvicorn`, `uvicorn.error` and `uvicorn.access` re-pointed at the same handler with
  `propagate=False`, so the server's lines share the format;
- `uvicorn.access` also gets a `HealthCheckFilter` that drops records whose request line path
  is `/health`.

Uvicorn applies its own config before importing the app; ours replaces it afterwards, which is
what we want.

The JSON formatter is about 25 lines in the same module, so no new dependency. It emits `time`
(ISO-8601 UTC), `level`, `logger`, `message`, `request_id`, `user` and, on exceptions, `exc`
(the formatted traceback) in the same object.

Alternative: a `--log-config` YAML for uvicorn. Rejected because it doesn't apply in tests or
scripts, and needs a second file per format.

### 2. Request context through a mutable holder in a contextvar

A pure ASGI middleware creates a `RequestContext(request_id, user)` dataclass for each request
and stores it in the contextvar `_request_ctx`:
- `request_id` comes from `X-Request-ID` (if it's at most 64 chars of `[A-Za-z0-9._-]`),
  otherwise `uuid4().hex[:16]`;
- the middleware adds the `X-Request-ID` response header.

`authorize` in `auth.py` (the app-wide dependency that decodes the token) sets `ctx.user = user.sub` on the holder it reads from the
contextvar.

A mutable holder is needed because FastAPI runs sync dependencies in a thread pool with a copied
context. Setting a new contextvar value there would not reach the endpoint, but mutating the
shared object does. `ContextFilter` copies `request_id` and `user` (or empty strings) onto every
record.

Background jobs started from a request (`ai_portfolio`, `recommendations` and
`technical_indicators` `background.py`) submit through `contextvars.copy_context().run`, so their
lines keep the triggering request id. Cron-triggered requests carry `X-Request-ID: cron-<job>-<epoch>`
(see §6), so backend lines join to the job line.

### 3. Lookup errors: only HTTP 404 means "not found"

- `_request` raises `OrderError` with a new `status_code: int | None` attribute (on `BrokerError`,
  default `None`).
- `get_order`, `get_order_by_client_id` and `get_position` return `None` only when
  `exc.status_code == 404`, and otherwise re-raise.
- `cancel_order` still returns `False` on any `OrderError`, but now logs a WARNING with order id
  and status.
- `reconcile.py` already catches `BrokerError` → "remaining" with `exc_info` for reconciliation.
  The settle path gets the same handling (verify at apply; add it if missing).
- `get_position` raising instead of returning `None` means a long-only-guard check during an
  outage now fails the sell, rather than treating the account as holding 0 and flagging the
  position exit-blocked. That is the safer reading. The bot's tick for that bot fails and retries
  next tick (existing behaviour for broker errors).
- `StubBroker` is unchanged.

### 4. Rejected bot entry → `rejected` decision outcome

- `ExecutionEngine.enter` catches `OrderError` (not `ConnectionError`, whose outcome is unknown
  and must keep its lease and fail the bot as today). `TradingDisabledError`, an `OrderError`
  subclass raised when the deployment may not trade, is re-raised so it still fails the bot and
  shows on the bot-health view.
- Only the `gateway.buy` call is wrapped: a failure while polling the submitted order is logged
  and left to reconciliation, never reported as a rejection.
- It returns `EngineOutcome(action="noop", detail=DecisionOutcome.REJECTED, message=str(exc))`.
  `EngineOutcome` gains an optional `message`.
- `_tick_session` uses `outcome.message` as the decision item's reason when present.
- New `DecisionOutcome.REJECTED = "rejected"`. The frontend adds `'rejected'` to
  `BotDecisionOutcome` and the label "Rejected".
- Exits are unchanged: `WouldShortError` already becomes `exit_blocked`, and other exit errors
  still fail the bot. A failed exit leaves a position the bot can't manage, and must be loud.

### 5. Where the event lines go

| Event | Site | Level |
|---|---|---|
| Broker submit | `AlpacaBroker.submit_order`: add `order_id`, `client_order_id`, `status` to the existing line | INFO |
| Rejection | `OrderGateway`: before re-raising an explicit rejection, log owner_kind, owner_id, purpose, side, qty, symbol, message | WARNING |
| Long-only refusal | `OrderGateway` line 147 gains owner_kind/owner_id/side/qty/symbol; the duplicate in `engine.py` (~335) is removed | WARNING |
| Bot fill | `book_entry_fill` / `book_exit_fill`: bot id, ticker, side, qty, price, client_order_id, reason | INFO |
| Kill-switch | `_tick_session` kill-switch branch: bot id, value, peak, drawdown pct | WARNING |
| Tick summary | `run_tick` end: processed/skipped/flattened/failed/reconciled | INFO |
| AI flow failures | `ai_portfolio/flows/{build,rebalance,close}.py`, `stop_loss.py` ×2, `executor.py` ×3: `logger.error(…, exc)` → `logger.exception(…)` | ERROR |
| Background crash | `submit_logged(executor, logger, what, fn, *args)` in `logging_config.py`, used by the three `background.py`: runs `fn` in a copy of the caller's context and logs an escaping exception before the future records it | ERROR+traceback |
| Recommendation failure | `recommendations/service.py` ~210: add module logger, `logger.exception` | ERROR |
| Quote failure | `AlpacaBroker` quote paths (~523–665): `_warn_quote(symbol, exc)`, rate-limited per symbol to once per 60 s via a module dict of monotonic timestamps | WARNING |
| Outage open/clear | `_record_outage` logs WARNING when transitioning to open; `_clear_outage` logs INFO when transitioning from open | WARNING/INFO |
| 503 handler | `api/app.py` `ConnectionError` handler: log path and message | WARNING |
| LLM run | a `log_agent_run(agent, model)` context manager in `agents/gateway.py`, wrapped around each `Runner.run` site (ai_portfolio, recommendations, universe, bot orchestrator, bot summary) | INFO |
| Notification sent | `notify/pushover.py` after a 2xx: title | INFO |

The `engine.py` "unresolved order; not trading it" line moves to DEBUG, since the decision log
now carries it.

Valuation fall-back warnings in `paper_trading/service.py` (market clock, quotes) are left as they
are. Their dominant cause is the quote failure, which is now rate-limited at the source.

### 6. Cron: one wrapper, one job table

The inline script generation is replaced by two mounted files, `cron/entrypoint.sh` and
`cron/job.sh`. The service mounts `./cron:/cron:ro` and runs `sh /cron/entrypoint.sh`.

- **`entrypoint.sh`:**
  - installs curl and tzdata, sets the timezone and writes the token file as today;
  - builds `/etc/crontabs/root` from a job table of `name|schedule-var|path|max-time` lines;
  - runs `exec crond -f -l 8`, so crond is PID 1.
- **`job.sh <name> <path> <max-time>`:**
  - redirects its output to `/proc/1/fd/1`, because busybox crond discards job output;
  - logs `<iso-time> job=<name> start`;
  - runs `curl -sS -o /tmp/<name>.body -w '%{http_code}' --max-time <max> -X POST
    -H "X-Cron-Token: …" -H "X-Request-ID: cron-<name>-<epoch>" …`;
  - logs `<iso-time> job=<name> ok|FAIL status=<code> duration=<s>s` and, on FAIL, the first
    200 bytes of the body or curl's error;
  - curl exit 28 is recorded as `status=timeout`.
- **Time limits:**
  - `bot-tick` and `stop-loss`: 280 s (they run every 5 minutes);
  - `rebalance` and `crypto-rebalance`: 1800 s;
  - `price-ml` and `fundamentals`: 3600 s;
  - all others: 900 s.
- **Schedules:** the env var names and defaults are unchanged.

### 7. Container log rotation

A top-level `x-logging: &default-logging` (`driver: json-file`, `max-size: 10m`, `max-file: "3"`)
is applied with `logging: *default-logging` to every service, including the new ones. Worst case
is about 30 MB per container.

### 8. `--reload` only when asked

The backend command becomes:

```sh
alembic upgrade head && if [ "$BACKEND_RELOAD" = true ]; then set -- --reload --reload-dir /app/src; fi; exec uvicorn cadence.api.app:app --host 0.0.0.0 --port 8000 "$@"
```

`BACKEND_RELOAD` is passed through from `.env`. `.env.dev.example` sets it to `true`;
`.env.example` documents it as off.

The source bind mount stays, which is unchanged. A restart is now only explicit, through
`docker compose up`. Using `exec` also lets uvicorn receive SIGTERM for a graceful stop.

### 9. Database and LiteLLM hygiene

- `create_engine(..., hide_parameters=settings.CADENCE_ENVIRONMENT.upper() != "DEV")`.
- `litellm/config.yaml` sets `general_settings.store_prompts_in_spend_logs: false` and
  `litellm_settings.redact_user_api_key_info: true`. Verify the key names against the pinned
  LiteLLM version at apply time, and check that the proxy starts.

### 10. Loki stack as the `logging` profile

Three services, all `profiles: ["logging"]`, `logging: *default-logging` and `restart:
unless-stopped`. Images are pinned to the current stable multi-arch tags at apply time (check that
an `arm64` manifest exists).

- **`loki`** (`grafana/loki`):
  - single-binary, config `observability/loki.yaml`;
  - filesystem storage on the named volume `lokidata`, tsdb schema v13;
  - `limits_config.retention_period: 336h`, compactor `retention_enabled: true`;
  - `ingestion_rate_mb` kept low;
  - not published to the host;
  - `mem_limit: 384m`.
- **`alloy`** (`grafana/alloy`):
  - config `observability/config.alloy`, with `/var/run/docker.sock` mounted read-only;
  - `discovery.docker` filtered on `com.docker.compose.project=${COMPOSE_PROJECT_NAME}`, so each
    environment collects only its own containers;
  - `loki.source.docker` relabels `service` from `com.docker.compose.service`, and adds the
    static label `environment=${CADENCE_ENVIRONMENT}`;
  - `loki.process` parses JSON lines (`stage.json` → `level`, `logger`, `request_id`), extracts
    `level` from text lines with a regex, and promotes only `level` to a label (`logger` and
    `request_id` stay in the line, to keep label cardinality low);
  - cron lines get `job` and `result` extracted as structured metadata;
  - `mem_limit: 192m`.
- **`grafana`** (`grafana/grafana`):
  - published at `127.0.0.1:${GRAFANA_PORT:-3000}`; DEV's example uses 3001;
  - `GF_SECURITY_ADMIN_PASSWORD` is required from `.env` (compose `${…:?}` error if the profile
    is on without it);
  - anonymous access and sign-up are off;
  - provisioning from `observability/grafana/`:
    - the Loki data source;
    - a "Cadence logs" dashboard: error rate by service, recent ERROR lines, cron job outcomes,
      order and fill events, bot tick summaries;
    - alert rules.
  - `mem_limit: 256m`;
  - named volume `grafanadata`.
- **Alert rules (Grafana-managed, LogQL):**
  - `count_over_time({environment="$env", level="ERROR"}[5m]) > 0`, evaluated every 1 m;
  - any cron `result="FAIL"` in 5 m;
  - absence of an `ok` line for the daily jobs `snapshot`, `bot-snapshot` and `reconcile` over
    26 h, with a mute timing for weekends and Monday until 17:00 ET (weekday-only jobs).
- **Contact point:** Pushover, using the existing `PUSHOVER_*` env, so alerts reach the same
  phone as the daily notifications. If those are unset, only the Grafana UI shows alerts.
- **Logs while the profile runs:** the environment should run with `LOG_FORMAT=json`, and docs
  say so. Text lines are still collected; only their level extraction is regex-based.
- **Footprint:** about 0.6–0.8 GB of RAM per environment that enables it. On the Pi, enable it on
  QA; on DEV only when needed.
- **Remote access:** an SSH tunnel to the 127.0.0.1 port, or Caddy later. Documented in
  `docs/environments.md`.

The Alloy container needs the Docker socket. That is read access to every container on the host,
so the socket is mounted read-only and nothing else is mounted.

## Risks / Trade-offs

- **[Risk] INFO volume.** Turning INFO on may be noisy (bot tick every 5 min, per-ticker
  executor lines). → Mitigation: rotation bounds the disk. The noisiest repeat line moves to
  DEBUG, quote warnings are rate-limited, and `LOG_LEVEL` can be raised per environment.
- **[Risk] Lookup errors now propagate.** `get_position` and `get_order` raise where they used
  to return `None`, and a caller that relied on `None` during outages could now fail. →
  Mitigation: grep every caller at apply. Reconcile and settle catch `BrokerError`. Engine and
  gateway failures fail one bot for one tick, which is the existing broker-error behaviour.
- **[Risk] Docker socket in Alloy.** → Mitigation: mounted read-only, opt-in profile, no
  published port.
- **[Risk] Loki on an SD card.** It adds write load. → Mitigation: 14-day retention, low
  ingestion limits, opt-in.
- **[Trade-off] One stack per environment.** This costs RAM twice if DEV and QA both enable it.
  The user chose this for isolation and simplicity.
- **[Risk] Busybox crond output.** Writing to `/proc/1/fd/1` assumes crond is PID 1. →
  Mitigation: `exec crond` in the entrypoint. Verify on the DEV stack that `docker compose logs
  cron` shows a job line.

## Migration Plan

1. Deploy `release/2026.17.2` to QA as usual. This change adds no migration (17.2's migration
   comes from the decision-log change).
2. Before restarting, add `LOG_LEVEL`, `LOG_FORMAT` and (optionally) `GRAFANA_PORT` and
   `GF_SECURITY_ADMIN_PASSWORD` to QA's `.env`. Leave `BACKEND_RELOAD` unset.
3. To enable the store, run `docker compose --profile logging up -d --build --wait`. Without the
   profile flag, the stack does not start.
4. **Rollback:** redeploy the previous branch. To get rid of the log stack, `docker compose
   --profile logging down` stops it; remove the `lokidata` and `grafanadata` volumes to delete
   its data.

## Open Questions

- Keycloak OIDC login for Grafana, and Caddy exposure: deferred.
- Whether PRD on its own host should ship logs to a central Loki: deferred until PRD's host is
  decided.
