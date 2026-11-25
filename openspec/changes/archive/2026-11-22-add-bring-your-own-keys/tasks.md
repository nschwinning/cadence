## 1. Spike and storage

- [x] 1.1 Spike: pin the LiteLLM image to a released tag in `docker-compose.yml`. Remove the provider keys from `litellm/config.yaml` and add `configurable_clientside_auth_params: ["api_key"]` to each deployment. Verify by hand against the running proxy that a Responses-API call through the openai-agents SDK with `extra_body={"api_key": ...}` succeeds, and that the same call without a key fails. Record the result in design.md; if it fails, stop and use the fallback in the Risks section.
- [x] 1.2 Add `cryptography` as a direct dependency. Create the `credentials` package: models (`credential_entries`, `credential_import`), `CADENCE_SECRETS_KEY` config, MultiFernet helpers, and a startup check that refuses to start when the secret is missing or cannot decrypt a row. Verify with unit tests: round-trip, rotation, wrong key, missing key.
- [x] 1.3 Alembic migration for the two tables (unique `(owner_user_id, provider)` NULLS NOT DISTINCT, FK cascade). Verify upgrade/downgrade/upgrade on a scratch DB.

## 2. Key sets and resolution

- [x] 2.1 `credentials.service`: `KeySet`, set/replace/remove with hint and verify status, masked read, `key_set(owner | PLATFORM)`, and `MissingKeysError`. Verify with pytest: secrets never appear in the masked read or in the repr of `KeySet`.
- [x] 2.2 Verification on save with a short timeout: Alpaca via `probe_account_mode`, which must equal the configured mode; OpenAI and Anthropic via `GET /v1/models`; Pushover via validate; web search not verified. Verify with pytest using fake HTTP sessions: valid, rejected, and wrong-mode cases.
- [x] 2.3 Alpaca change block: an open session with positions or orders, an active bot, or an active orchestrator refuses PUT/DELETE of `alpaca`, naming what is open; other providers are always allowed. Verify with pytest.
- [x] 2.4 `KeyResolver` dependency (`for_owner`, `platform`), providing `broker()`, `market_data()`, `news()` and `notifier()`. Remove the settings fallbacks from `AlpacaBroker`, `RestMarketData`, `AlpacaNewsSource` and `PushoverNotifier`. A stub broker is created per call when `ALPACA_STUB`. Add a conftest fixture that overrides the resolver with per-owner fakes. Verify that the existing suite passes.
- [x] 2.5 Exception handler mapping `MissingKeysError` to 409 `missing_keys` with the missing providers. Verify with pytest.

## 3. Consumers

- [x] 3.1 Routers: paper-trading, AI-portfolio, dashboard, bots and orchestrators resolve the owner's keys (the guards store the owner on `request.state`; creates use the caller). Add up-front `require_keys` checks on actions. Broker reads degrade to "unavailable" when keys are missing. Verify with pytest: an action refused with 409 writes nothing; an admin reading another user's session uses the owner's broker.
- [x] 3.2 AI runtime: `run_keys` ContextVar; `run_config_for_trace` adds `extra_body.api_key` for the model's provider and `cadence_account` metadata. The no-proxy path uses a per-run OpenAI client and rejects Claude. A missing provider key fails before any request. Wrap every agent entry point (build, rebalance, close, orchestrator, briefing/sentiment paths with owner keys; universe evaluation, recommendations, bot summary with platform keys). Verify with pytest using captured run configs.
- [x] 3.3 Web search reads its provider and key from the run's `KeySet`. Update the web-search tests to the new error messages. Verify with pytest.
- [x] 3.4 Cron jobs grouped by owner (daily rebalance, crypto rebalance, reconcile, snapshot, daily-run-snapshot, stop-loss scan, bot tick, bot snapshot, orchestrator run-due, orchestrator background `broker_factory`), with `skipped_owners` in job results. Per-owner failures are isolated. The market-calendar check uses the platform broker, falling back to an owner's broker. Verify with a pytest walk: two owners with recording fake brokers, one without keys; assert no cross-owner calls and the skip reason.
- [x] 3.5 `reconcile_orders(account_user_id=...)` with per-account brokers; the bot tick and daily snapshot reconcile per owner. Verify with pytest: two accounts, plus one with missing keys left unbooked.
- [x] 3.6 Admin service on the admin's own holdings and broker (overview, committed cash, positions comparison, unresolved orders, flatten, restore, write-off, reconcile). Verify with pytest: another user's positions don't count, and an admin without keys sees "missing Alpaca keys".
- [x] 3.7 Environment and status: `/system/environment` uses the caller's broker (no keys → `unknown`, trading disabled, reason). `/system/status` probes the caller's keys, plus the platform set for admins. Verify with pytest.
- [x] 3.8 Guard test: grep `src/cadence` for reads of `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `OPENAI_API_KEY`, `SERP_API_KEY`, `SERPER_API_KEY` and `PUSHOVER_*` outside `config.py` and the import module, and fail if any exist.

## 4. Endpoints, import and config

- [x] 4.1 `GET/PUT/DELETE /api/v1/me/credentials[/{provider}]` (GET for viewers, changes for traders) and `/api/v1/admin/platform-credentials[...]`. Verify with pytest: masking, roles, an admin cannot reach another user's set, and the auth route walk still guards everything.
- [x] 4.2 One-time import at startup (advisory lock, marker row, legacy owner incl. Pushover, platform excl. Pushover, key-free log line). Verify with pytest: first start imports, a restart after emptying does not, and no import happens when entries already exist.
- [x] 4.3 `docker-compose.yml`: the backend gets `CADENCE_SECRETS_KEY` and `ANTHROPIC_API_KEY`; LiteLLM no longer gets provider keys. Update `.env.example` and `.env.dev.example`. Verify with `docker compose config`.

## 5. Frontend

- [x] 5.1 API client and types for credentials; Settings "API keys" card (status, hint, last verified, Replace/Remove, provider-specific fields, error display). Verify with vitest.
- [x] 5.2 Admin "Platform keys" card replacing the shared-account notice. Verify with vitest.
- [x] 5.3 `useMissingKeys` banner, 409 `missing_keys` prompt linking to Settings, and model pickers filtered by provider keys. Verify with vitest.

## 6. Docs and verification

- [x] 6.1 `docs/environments.md`: generating and backing up `CADENCE_SECRETS_KEY`, the import on first start, removing `.env` keys afterwards, rotation, and rollback.
- [x] 6.2 Backend: `cd backend && uv run ruff check . && uv run mypy src/cadence && uv run pytest` (local test DB up and torn down afterwards).
- [x] 6.3 Frontend: `cd frontend && npm run typecheck && npx vitest run && npm run build`.
- [x] 6.4 `openspec validate add-bring-your-own-keys --strict` passes.
