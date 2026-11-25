## Why

Since `add-user-ownership`, every user's data is separate, but they all still trade on one Alpaca
account and spend one set of AI, web-search and notification keys from `.env`. That means one
person pays for everyone's AI usage and every user's orders land in the same brokerage account.
Each user must bring their own keys before Cadence can be opened to other people.

## What Changes

- **Per-user API keys**, stored encrypted in the database and entered on the Settings page:
  - Alpaca: required to trade.
  - OpenAI and/or Anthropic: at least one is needed for AI features, and a model can only be used
    with its provider's key.
  - Serper or SerpAPI: for AI web research.
  - Pushover: optional; without it there are no push notifications.

  Keys are checked when saved where the provider allows it. They are never returned by the API;
  only the last four characters are shown.
- **Read-only without keys.** A user who lacks a key an action needs can still browse their data,
  but the action is refused with "Add your keys in Settings", naming the missing keys. There is no
  fallback to anyone else's keys.
- **Everything runs on the owner's keys.** Requests and scheduled jobs use the keys of the user
  who owns the portfolio, bot or orchestrator:
  - trading, market bars and news use the owner's Alpaca keys;
  - AI runs use the owner's provider key;
  - web research uses the owner's search key;
  - push notifications use the owner's Pushover key.

  Daily jobs group the work by owner and skip owners who are missing a key, recording why.
- **Platform keys.** Admins edit a separate key set (AI, web search, Alpaca) on the Admin page.
  Shared jobs run on it: universe evaluation, asset recommendation runs, asset lookups when adding
  assets, bot summaries and market-calendar checks.
- **Alpaca key changes are blocked** while the user has an open portfolio, an active bot or an
  active orchestrator, because those positions live on the old account. Other keys can change at
  any time.
- **The brokerage account is per user:**
  - the environment badge, trading guard and order reconciliation work on the signed-in user's
    (or the owner's) account;
  - the Admin page's account overview, flatten, restore and write-off work on the admin's own
    account and their own tracked holdings;
  - the "all users share one Alpaca account" notice is removed.
- **AI calls go through the LiteLLM proxy with the caller's key.** The proxy no longer holds any
  provider key; every request carries the run's own key, and spend logs record the user (or
  `platform`).
- **BREAKING (operations):** after this release, `ALPACA_API_KEY`/`ALPACA_SECRET_KEY`,
  `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `SERP_API_KEY`/`SERPER_API_KEY` and
  `PUSHOVER_USER`/`PUSHOVER_TOKEN` are no longer used at runtime:
  - on the first start they are imported once into both the legacy owner's key set and the
    platform key set;
  - a new required secret, `CADENCE_SECRETS_KEY`, encrypts the stored keys and must be backed up.

## Capabilities

### New Capabilities

- `api-credentials`: per-user and platform key sets, covering:
  - encrypted storage and the masked read model;
  - verification on save;
  - the Settings and Admin editors;
  - the missing-key gate on actions;
  - the Alpaca key-change block;
  - the one-time import from `.env`;
  - resolving which key set a request or job uses.

### Modified Capabilities

- `user-accounts`: the "Shared brokerage notice" requirement is removed; each user trades on their
  own Alpaca account.
- `broker-account-admin`: the account overview, positions comparison, flatten, restore and
  write-off work on the admin's own Alpaca account and their own tracked holdings.
- `deployment-environment`: the verified account mode, mismatch and trading guard are determined
  per user from that user's Alpaca keys. The configured mode stays deployment-wide.
- `ai-model-gateway`:
  - runs authenticate with the run's own provider key;
  - the proxy holds no provider keys;
  - spend is attributed to the user or the platform;
  - without the proxy, only OpenAI models are available, called with the user's OpenAI key.
- `web-search`: the provider and key come from the run's key set instead of settings.
- `system-status`: credential status is reported per user (and, for admins, for the platform set).
- `order-journal`: reconciliation resolves each order against the brokerage account it was placed
  on.

## Impact

- **Backend:**
  - New `credentials` package: models, Fernet encryption, service, verification and resolution.
  - A migration for the credential tables.
  - Broker, market-data, news, notifier, web-search and AI-gateway construction switches from
    `settings` to the resolved key set. `get_broker` becomes `broker_for(owner)`, and the per-run
    key context is held in ContextVars.
  - Cron routes and background jobs are grouped by owner.
  - The Admin service is filtered to the admin's own holdings.
  - The `/system/environment` and `/system/status` endpoints become per user.
  - New endpoints: `GET/PUT/DELETE /api/v1/me/credentials/{provider}` and
    `/api/v1/admin/platform-credentials/{provider}`.
  - New direct dependency: `cryptography`.
- **LiteLLM:** `litellm/config.yaml` drops its provider keys and enables client-side `api_key` per
  deployment. The proxy image version is pinned to one that honours that setting.
- **Frontend:**
  - Settings page with an API keys section.
  - Admin page with a Platform keys section; the shared-account notice is removed.
  - A missing-keys banner and prompt on refused actions.
  - Model pickers limited to the providers the user has keys for.
- **Config and docs:** `CADENCE_SECRETS_KEY` added to the `.env` examples; `docs/environments.md`
  covers key setup, backup and the import on first start.
- **Not in scope:**
  - per-user cron schedules;
  - per-user AI budgets or limits;
  - showing platform spend in the UI;
  - rotating `CADENCE_SECRETS_KEY` through the UI. Rotation is documented as a manual step,
    supported by MultiFernet.
