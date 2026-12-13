## Context

- `settings.RECOMMENDER_MODEL` (env, default `gpt-5-mini`, now retired) is read directly in four places: `recommendations/service.py` (run default), `assets/universe_agent.py` (evaluation), `strategy_bots/summary_agent.py` (`get_bot_summary_model` and the agent run) and `agents/factory.build_agent` (default). Several of these have no DB session in hand (the agent factory, the summary agent's `_run`).
- Portfolio models are already switchable (`add-model-migration-and-outage-errors`: catalog `retired` flag, `is_retired_model`, `migrate_session_models`, Health migrate UI). Orchestrators store `model` at creation and have no change path; the Health retired list is built from portfolio sessions only.
- Admin is `Account.is_admin`; `/admin/*` is already admin-gated by the auth layer when `AUTH_ENABLED`, and with auth off the legacy owner is an admin. Provider keys are per-user (BYOK): each AI feature already refuses with a missing-keys 409 for the caller lacking the model provider's key.

## Goals / Non-Goals

**Goals:**
- Fix a retired recommender or orchestrator model entirely from the UI, immediately, no restart.
- One resolver for "the recommender model" so no consumer can drift back to the raw env value.
- Orchestrators covered by the same retired-model Health + migrate flow as portfolios.

**Non-Goals:**
- A general settings framework, per-user preferences, or editing the model catalog (stays the `AIModel` enum; adding a model is still a code change plus a LiteLLM alias).
- Changing `AI_PORTFOLIO_MODEL` (new-build default) at runtime.
- Validating provider keys when saving the setting.

## Decisions

1. **Storage: a small `app_settings(key text PK, value text, updated_at, updated_by uuid null)` table.** One additive migration; the recommender model is the only key now. Alternatives: a dedicated single-row `recommender_config` table (less reusable, same cost) or rewriting the `.env` file (no — containers, secrets, no atomicity). Keys are an enum in code so unknown keys cannot be written.

2. **Resolver: `get_recommender_model(db: Session | None = None) -> ResolvedModel(model, source)`** in a new `cadence/platform_settings` module. It reads the row (opening a short `SessionLocal` session when none is passed — a single PK lookup per AI call, negligible next to an LLM call), validates the stored value is still a catalog member (a corrupt/unknown value falls back to env and logs a warning), and returns `setting` or `env` as the source. All four consumers call it; `settings.RECOMMENDER_MODEL` is then read only inside the resolver. A retired stored value is returned as-is, flagged retired by the reader — never silently swapped, since silently running a different model than shown would be worse than a visible failure.
   - Alternative: cache the value in-process with a TTL. Rejected: multi-process deploy (workers/cron) would show stale values for the TTL, and the lookup is cheap.

3. **API under `/admin/settings`, with an explicit in-handler admin check.** The prefix guard only applies when auth is enabled and trusts route templates; the handler additionally raises 403 when `not account.is_admin` (reusing the `CurrentAccount` dependency), matching the spec's "holds regardless of auth configuration". Validation reuses `_validated_target_model` semantics (catalog member, not retired → `InvalidModelError` → 422) extracted/shared with the paper-trading service rather than re-implemented.

4. **No provider-key check on save.** Keys are per-user; the admin's keys say nothing about other users, and every consumer already returns missing-keys 409 for the caller lacking the provider's key. The card's copy mentions the operator must have the LiteLLM alias/provider key in place.

5. **Health: admin-only field on the existing automation block** (`recommender_model_retired: {model} | null`), populated only when the caller `is_admin`. `HealthSection` renders a warning with a link to `/admin#recommender-model` and includes it in the "all healthy" condition. Non-admins get `null` and are unaffected. Alternative: a separate endpoint polled by Health — rejected, extra request and a second loading/error state for one boolean.

6. **Orchestrator model change reuses the portfolio-session pattern**: `change_orchestrator_model` in `bot_orchestrator/service.py` (validate target, refuse archived, commit), `PUT /bot-orchestrators/{id}/model` guarded by the same `ActOrchestrator` dependency as stop/archive, and a `ModelSwitcher` on the detail page. The in-flight decision run (if any) is untouched; it finished or will finish on the model it started with — runs already record their model.

7. **One migrate operation for both kinds.** `migrate_session_models` is extended (or wrapped by a thin `migrate_models`) to also update non-archived `BotOrchestrator` rows in the owner scope in the same transaction; the response keeps `migrated_session_ids` and adds `migrated_orchestrator_ids`. The Health retired list gets a `kind` (`portfolio` | `orchestrator`, default `portfolio`, additive) on each entry; the frontend groups by model so one "Migrate to…" per model handles both. Alternative (a separate orchestrator-migrate endpoint and second button) rejected: two actions for one deprecation event is more error-prone.

## Risks / Trade-offs

- **Stored model later retired** → surfaced on the Admin card and Health (admin-only); consumers fail visibly like today rather than silently substituting.
- **Resolver DB read in a path that already holds a transaction** → the no-arg form uses its own short session, so it cannot interfere with the caller's transaction.
- **Admin changes the model to one whose LiteLLM alias isn't mapped** → AI calls fail until the operator maps it; documented in the card copy. Out of scope to probe.
- **`/admin/settings` on a deployment with auth disabled** → the legacy owner is an admin, so it works; the explicit check keeps the same semantic.
- **Depends on `add-model-migration-and-outage-errors`** (retired flag/migrate/Health list) → sync/archive it before applying this change.

## Migration Plan

1. Deploy the additive `app_settings` migration (no data change; empty table ⇒ env fallback, identical behavior to today).
2. After deploy an admin sets the recommender model on the Admin page; orchestrators on a retired model are migrated from Health.
3. Rollback: the table is additive and unused by older code; reverting the code returns to env-only behavior.
