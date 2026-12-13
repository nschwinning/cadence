## Why

When a provider retires a model, the app should be fixable from the UI, not by editing env and redeploying. AI portfolios can already be re-pointed in-app, but two places cannot: the **recommender model** (the default for asset/watchlist recommendation runs, the universe evaluation and the bot-session summaries) is env-only (`RECOMMENDER_MODEL`, still `gpt-5-mini`, now retired), and **bot orchestrators** freeze their model at creation with no way to change it — an orchestrator on a retired model fails every run with no in-app remedy and is invisible to the Health retired-model list.

## What Changes

- **Admin-editable recommender model.** A new platform setting (a small `app_settings` key/value table, one migration) holds the recommender model. At call time the effective model is the stored setting, falling back to the `RECOMMENDER_MODEL` env value. One resolver replaces the direct env reads in the recommendation service, the universe-evaluation agent, the bot-session summary agent and the agent factory default; explicit per-call `model` overrides (e.g. a run's chosen model) still win.
- **Admin-only API.** `GET /admin/settings` reports the effective recommender model, its source (`setting` | `env`), whether it is retired, and the catalog; `PUT /admin/settings/recommender-model` changes it. Only non-retired catalog models are accepted (422 otherwise); non-admins get 403 on both endpoints regardless of the auth toggle.
- **Admin page card.** A "Recommender model" card shows the current model and its source, a select of non-retired models and a Save action, plus a prominent warning when the effective model is retired.
- **Health warning.** The dashboard Health section warns (admins only) when the effective recommender model is retired and links to the Admin card; "All healthy" requires it clear.
- **Orchestrator model change.** `PUT /bot-orchestrators/{id}/model` plus a switcher on the orchestrator detail page, under the same acting rules as stop/archive (not for archived orchestrators; non-retired catalog models only). Past decision runs keep their recorded model.
- **Orchestrators in the retired-model flow.** The existing "Migrate to…" operation also moves orchestrators of the in-scope owners from the retired model to the target, and the Health retired-model list includes orchestrators.

Not in scope: per-user model preferences, the default for new portfolio builds (`AI_PORTFOLIO_MODEL` stays env; builds already let the user pick a non-retired model), editing the catalog itself (still a code-defined enum), the LiteLLM gateway alias mapping (the operator still maps new aliases there), and rewriting the model recorded on past runs/events.

Depends on `add-model-migration-and-outage-errors` (retired-model catalog flag, migrate endpoint, Health retired list), which is applied but not yet synced/archived; sync/archive it first.

## Capabilities

### New Capabilities

- `admin-settings`: the admin-only platform settings store and API, starting with the recommender model — effective-model resolution (setting over env), validation, admin-only access, and the retired-model flag.

### Modified Capabilities

- `asset-recommendations`: "Select the AI model for a recommendation run" — the default model for a run that names none is the effective recommender model (admin setting over env).
- `bot-orchestrator`: adds changing an orchestrator's model and migrating orchestrators off a retired model.
- `dashboard`: Health data gains the retired-recommender-model flag and lists retired-model orchestrators.
- `app-shell`: Admin "Recommender model" card, Health warnings, and the orchestrator model switcher.

## Impact

- **Backend:** new `settings` module (model + resolver + service) and migration for `app_settings`; `recommendations/service.py`, `assets/universe_agent.py`, `strategy_bots/summary_agent.py`, `agents/factory.py` read the resolver instead of `settings.RECOMMENDER_MODEL`; `api/routers/admin.py` (settings endpoints), `api/routers/bot_orchestrators.py` (model endpoint), `paper_trading/service.migrate_session_models` and the migrate route (orchestrators), `dashboard/service.py` + `api/schemas.py` (new health fields).
- **Frontend:** `AdminPage` card, `HealthSection` warnings, orchestrator detail switcher, API hooks and types.
- **Data:** one additive migration; no change to existing rows.
