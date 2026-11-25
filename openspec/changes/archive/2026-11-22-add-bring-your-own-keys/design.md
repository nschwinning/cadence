## Context

`add-user-ownership` gave every portfolio, session, AI event, bot, orchestrator and broker order
an owner (`owner_user_id`, `broker_orders.account_user_id`). The keys, however, are still read
from `settings`:

- **Broker:** `broker.get_broker()` builds `AlpacaBroker()` from settings (or a fresh
  `StubBroker()` per call when `ALPACA_STUB`). It is injected as `BrokerDep` in seven routers and
  used as `broker_factory` by the orchestrator background job.
  - `AlpacaBroker`, `RestMarketData` and `AlpacaNewsSource` already accept explicit keys and only
    fall back to settings.
  - The environment probe cache is already keyed by a credentials fingerprint.
- **AI:** `agents/gateway.configure_model_gateway()` sets one global `AsyncOpenAI` client at
  startup. Without LiteLLM, the SDK's implicit client reads `OPENAI_API_KEY` from the
  environment. Per-run metadata is already carried in a ContextVar and sent as the
  `x-litellm-spend-logs-metadata` header.
- **Web search:** `agents/tools.web_search` reads its provider and keys from settings at call
  time. Per-run state (budget, research log) is already held in ContextVars.
- **Notifications:** `notify.get_notifier()` returns `PushoverNotifier` (reading settings at send
  time) or `NullNotifier`.
- **Cron routes:** about ten cron-token routes loop over every session, bot or orchestrator
  regardless of owner. The shared jobs (universe evaluation, recommendations, bot summary) use the
  same global keys.
- **Admin page:** `admin/service` sums every owner's holdings against one account.
- **Encryption:** there is no secret-storage code yet. `cryptography` is only installed
  transitively, through `pyjwt[crypto]`.

## Goals / Non-Goals

**Goals:**
- Every call to a provider uses exactly one key set, chosen from the object being worked on:
  - the owner's key set for owned objects;
  - the platform key set for shared jobs.

  Nothing reads provider keys from settings after the one-time import.
- Keys are encrypted at rest, never readable through the API, and never logged.
- An upgraded deployment keeps trading on the same Alpaca account without manual steps, apart
  from setting `CADENCE_SECRETS_KEY`.
- The LiteLLM key-leak class of bugs cannot apply, because the proxy holds no provider keys.

**Non-Goals:**
- Per-user cron schedules, budgets and spend limits.
- Displaying platform spend.
- Rotating `CADENCE_SECRETS_KEY` from the UI. It is documented as a manual step, made possible by
  MultiFernet.
- Letting admins see other users' broker accounts.
- Paper vs live per user: the mode stays deployment-wide.
- Supporting a key set that mixes Serper and SerpAPI. A set holds one web-search provider.

## Decisions

### 1. Storage: one encrypted row per (key set, provider)

New `credentials` package with a single table, `credential_entries`:

| Column | Notes |
|---|---|
| `id` | |
| `owner_user_id` | FK `users.id` `ON DELETE CASCADE`; NULL means the platform set |
| `provider` | `alpaca` \| `openai` \| `anthropic` \| `web_search` \| `pushover` |
| `ciphertext` | bytea: the Fernet token of a JSON payload, e.g. `{"key_id","secret"}`, `{"api_key"}`, `{"provider","api_key"}`, `{"user","token"}` |
| `hint` | last 4 characters of the main key |
| `search_provider` | non-secret, web search only |
| `verified_at`, `verify_status` | |
| `updated_at` | |

Constraints:

- unique on `(owner_user_id, provider)`, with `NULLS NOT DISTINCT` so the platform set also gets
  one row per provider (the compose image is `postgres:16`, which supports it);
- a one-row `credential_import` marker table (`imported_at`), so the import runs at most once
  (spec: "Import runs once").

Encryption:

- Fernet, via the `cryptography` package added as a direct dependency.
- The key comes from `CADENCE_SECRETS_KEY`: one or more comma-separated Fernet keys. The first
  encrypts and all of them decrypt (MultiFernet), so rotation is "prepend the new key, restart,
  re-save".
- At startup, if any entry exists and the key is missing or cannot decrypt a sample row, the
  backend refuses to start with a key-free error.
- *Alternatives:*
  - Keycloak user attributes: readable by realm admins, and there is no platform set.
  - Vault: too heavy for a Pi deployment.
  - pgcrypto: the key would travel inside SQL.

### 2. Resolution: a `KeySet` value and one resolver

`credentials.service.key_set(db, owner_id | PLATFORM) -> KeySet` decrypts the set once per
request or job. It is a frozen dataclass holding optional `alpaca`, `openai`, `anthropic`,
`web_search` and `pushover` entries.

Factories take a `KeySet` instead of reading settings:

- `broker_for(keys)`: `StubBroker()` when `ALPACA_STUB` (a fresh in-memory broker per call is
  already per-user isolation), otherwise `AlpacaBroker(api_key, secret, paper=settings.ALPACA_PAPER)`.
  Raises `MissingKeysError(["alpaca"])` when the Alpaca entry is unset.
- `market_data_for(keys)` and `news_source_for(keys)`.
- `notifier_for(keys)`: `NullNotifier` when there is no Pushover entry.

`get_broker()`, `get_market_data()`, `get_notifier()` and the settings fallbacks in the
constructors are removed. Tests override them today, so they are replaced by:

- one FastAPI dependency, `get_key_resolver`, returning a `KeyResolver` with
  `for_owner(user_id)` and `platform()`, each giving a `ResolvedKeys` with
  `.broker()`, `.market_data()`, `.news()`, `.notifier()` and `.keys`;
- a conftest fixture that overrides it with fakes, so tests inject a stub broker per owner (and
  can prove that Alice and Bob get different brokers).

Routes acting on an owned object resolve the keys from the object's owner. The ownership guards
already look the owner up, so the owner id is also stored on `request.state`. Create routes use
the caller's id. Shared routes use `platform()`.

*Alternative:* a ContextVar "current owner" read deep inside factories. Rejected for brokers,
because explicit passing keeps every per-owner loop honest. ContextVars are used only for the AI
and web-search tool layer (see 3), where the SDK gives no other seam.

### 3. AI and web search: a per-run key ContextVar

`agents/runtime.run_keys(keys: KeySet, account: str)` is a context manager that sets a ContextVar
read at the `Runner.run` boundary.

With LiteLLM, the global client stays (base URL plus the proxy credential). `run_config_for_trace`
already builds the per-run `RunConfig`; it now also sets:

- `ModelSettings.extra_body = {"api_key": <provider key for the model>}`;
- spend-log metadata `cadence_account = <user id | "platform">`.

The provider is derived from the catalog model id (`gpt-*` → OpenAI, `claude-*` → Anthropic).
`litellm/config.yaml` changes:

- the `api_key: os.environ/...` lines are dropped;
- each deployment gets `configurable_clientside_auth_params: ["api_key"]`;
- the image tag is pinned to a version that honours it.

Because the proxy has no keys, a request that somehow lacks `api_key` fails instead of using
someone else's key. That rules out the known LiteLLM issues where a request without a client key
reused another caller's key (#17115, #36794).

**Spike result (task 1.1, 2026-11-22, image `ghcr.io/berriai/litellm:v1.110.2`, proxy without any
provider key, calls through the openai-agents SDK on the Responses API):**

- OpenAI with `extra_body.api_key`: OpenAI received exactly that key (its 401 echoed the masked
  per-request key).
- Anthropic with `extra_body.api_key`: the request reached Anthropic with that key.
- No key: OpenAI is called with no key and refuses; Anthropic is refused by the proxy itself.
- A no-key request right after a keyed one did not reuse the previous key.

So the per-request key works as designed, and the fallback in Risks is not needed. When the local
network intercepts TLS (Zscaler on the development Mac), the proxy container needs the
corporate CA via `SSL_CERT_FILE`; the Pi does not.

Without LiteLLM, the run builds an `OpenAIResponsesModel` with an `AsyncOpenAI(api_key=user
key)` per run, passed via `RunConfig.model_provider`. Claude ids are rejected ("the model proxy is
required").

A missing provider key raises `MissingKeysError([provider])` before any request.

Web search reads `keys.web_search` from the same ContextVar instead of settings.

Every agent entry point wraps its run in `run_keys`:

- the build, rebalance and close flows;
- orchestrator runs;
- universe evaluation, recommendations and bot summary (platform keys);
- the sentiment/briefing paths that call agents.

### 4. Gate: `MissingKeysError` → 409 `missing_keys`

The error carries the missing providers. A FastAPI exception handler maps it to
`409 {"code": "missing_keys", "missing": [...], "detail": "Add your keys in Settings"}`.

Actions check up front with a `require_keys(account_keys, needs)` helper, so nothing is written
before the refusal:

- create a portfolio or session: `alpaca` plus the model's provider;
- deploy a bot: `alpaca`;
- create or run an orchestrator: `alpaca` plus the model's provider;
- stop, flatten, close or rebalance: the same as their run.

Reads that need the broker (session list P&L, KPIs, dashboard) catch `MissingKeysError` and
degrade exactly as they do when the broker is unavailable.

### 5. Scheduled jobs: group by owner

Each cron service function that loops over sessions, bots or orchestrators gets a small
`for owner_id, items in group_by_owner(...)` wrapper:

- it resolves the owner's keys once;
- `MissingKeysError` adds `{owner, reason}` to a new `skipped_owners` list in the job result and
  moves on;
- other exceptions per owner are logged and counted, as per-item failures are today.

The bot tick calls `reconcile_orders(account_user_id=owner)` per owner, replacing the global BOT
reconcile. Market-open and calendar checks use the platform broker; if platform Alpaca is unset,
they fall back to the first owner's broker, and are skipped with a reason when there is none.

Shared yfinance/EDGAR jobs are unchanged.

### 6. Order journal and reconcile

`reconcile_orders` gains an `account_user_id` filter. A pass resolves each account's records with
that account's broker, skipping an account whose keys are missing. On-demand reconcile from a
session or the Admin page covers the caller's account. `account_user_id` is already written on
every record, so no migration is needed.

### 7. Admin page and environment

- `admin/service` functions take `owner_ids={admin.user_id}` (the same `owner_ids` pattern
  `add-user-ownership` introduced) and the admin's broker. This covers the Cadence quantities,
  committed cash, unresolved orders, write-off and reconcile.
- The shared-account notice is replaced by a "Platform keys" card.
- `environment.resolve_environment(broker | None, missing_reason)` is called with the signed-in
  user's broker. A user without keys gets verified mode `unknown`, trading disabled, and the
  reason "missing Alpaca keys".
- `ensure_trading_allowed(broker)` already runs per broker instance in the gateway, so the guard
  becomes per account automatically.
- `/system/status` probes the caller's keys, plus the platform set for admins.

### 8. Settings UI and endpoints

| Endpoint | Role |
|---|---|
| `GET /api/v1/me/credentials` | viewer (masked list) |
| `PUT /api/v1/me/credentials/{provider}` | trader |
| `DELETE /api/v1/me/credentials/{provider}` | trader |
| `GET/PUT/DELETE /api/v1/admin/platform-credentials[/{provider}]` | admin (already enforced by the `/admin` prefix rule) |

Verification on save is done server-side with a short timeout:

- Alpaca: `GET /v2/account` through the existing `probe_account_mode`. The result must equal the
  configured mode, otherwise the key is refused ("these keys belong to a live account").
- OpenAI: `GET /v1/models`.
- Anthropic: `GET /v1/models`.
- Pushover: `POST /1/users/validate.json`.
- Web search: not verified.

The Alpaca change block (open session with positions or orders, active bot, active orchestrator)
is checked in the service before the PUT or DELETE of `alpaca`.

Frontend:

- A Settings "API keys" card with a row per provider: status, hint, last verified, and
  Replace/Remove buttons.
- A `useMissingKeys()` hook drives a header banner.
- An axios/react-query error mapper turns a 409 `missing_keys` into the prompt, with a link to
  `/settings#keys`.
- The model pickers filter by the providers the user has keys for.

### 9. One-time import

A startup step runs after migrations and before the scheduler. If there is no `credential_import`
row and no entries exist, it:

- builds a `KeySet` from settings (`ALPACA_*`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, the
  configured web-search provider and key, `PUSHOVER_*`);
- writes it to the legacy owner's set (Pushover included) and to the platform set (Pushover
  excluded);
- inserts the marker and logs "provider keys imported; they can be removed from .env".

It runs in a single transaction, with an advisory lock against two workers. The settings fields
stay defined (and are read only here) until a later cleanup.

`docker-compose.yml` passes `ANTHROPIC_API_KEY` and `CADENCE_SECRETS_KEY` to the backend. The
LiteLLM service no longer receives `OPENAI_API_KEY`/`ANTHROPIC_API_KEY`.

## Risks / Trade-offs

- **[A missed `settings.*_KEY` read keeps a shared key in use.]** Mitigations:
  - a test greps `src/cadence` for those settings outside `config.py` and the import module;
  - a walk test runs each cron job with two owners whose fake brokers record calls, and asserts
    that no cross-owner call happens.
- **[The LiteLLM version does not honour `configurable_clientside_auth_params` on the Responses
  route.]** Mitigation: task 1 is a spike against the pinned image (a Responses call with
  `extra_body.api_key` while the proxy has no keys). If it fails, fall back to calling providers
  directly per run (OpenAI client per run; Claude via the in-process `LitellmModel` with
  `api_key`), and record spend in Cadence instead of the proxy.
- **[Losing `CADENCE_SECRETS_KEY` makes all stored keys unreadable.]** Mitigation: the docs require
  backing it up next to the DB backup. Recovery is re-entering the keys; the import does not
  re-run.
- **[Market-calendar checks depend on platform Alpaca keys.]** Mitigation: fall back to an owner's
  broker, and record a clear skip reason.
- **[Breadth: many call sites change at once.]** Mitigations:
  - the tasks are ordered so the resolver lands first, with the conftest override, and the
    existing tests keep passing with a single-owner fake;
  - each consumer is then switched in turn.
- **[DEV stub: a fresh `StubBroker` per call already forgets positions.]** This behaviour is
  unchanged; per-user isolation is trivially satisfied.

## Migration Plan

1. Back up the DB, then generate `CADENCE_SECRETS_KEY` with
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
   and add it to `.env`. Back it up separately.
2. Deploy. The Alembic migration creates the tables, and the startup import copies the `.env`
   keys.
3. Verify that Settings shows the keys as set, then remove the provider keys from `.env` (and
   from the LiteLLM service).
4. Rollback: downgrading drops the tables. The `.env` keys are still there until step 3, so the
   previous release keeps working.
