## 1. Platform settings store (backend)

- [x] 1.1 `app_settings` model + Alembic migration (down_revision = current head); register the model import in `tests/conftest.py`
- [x] 1.2 `platform_settings` module: key enum, `get_recommender_model(db=None) -> (model, source)` (setting → env fallback, unknown stored value → env + warning), `set_recommender_model` (non-retired catalog member, else `InvalidModelError`; stores `updated_at`/`updated_by`)
- [x] 1.3 Replace direct `settings.RECOMMENDER_MODEL` reads with the resolver in `recommendations/service.py`, `assets/universe_agent.py`, `strategy_bots/summary_agent.py` (`get_bot_summary_model` + run) and `agents/factory.py`; explicit per-call `model` still wins
- [x] 1.4 Tests: DB-over-env, env fallback, explicit override, unknown stored value fallback, retired/unknown rejected on set, each consumer uses the resolved model, change applies to the next call

## 2. Admin settings API (backend)

- [x] 2.1 `GET /admin/settings` (effective model, source, retired flag, catalog with `retired`) and `PUT /admin/settings/recommender-model` in `api/routers/admin.py` + schemas; explicit `account.is_admin` check → 403
- [x] 2.2 Tests: admin 200/422, non-admin 403 on both (auth enabled), retired effective model flagged, past recommendation runs keep their model

## 3. Orchestrator model change + migration (backend)

- [x] 3.1 `change_orchestrator_model` service + `PUT /bot-orchestrators/{id}/model` (same acting dependency as stop/archive; non-retired catalog only; archived refused; no AI call, no run started)
- [x] 3.2 Extend the retired-model migrate operation to move in-scope non-archived orchestrators in the same transaction; response gains `migrated_orchestrator_ids`
- [x] 3.3 Tests: owner change, retired/unknown/archived refused, another user's orchestrator refused, past runs keep model, migrate moves both kinds, out-of-scope/archived untouched

## 4. Dashboard health data (backend)

- [x] 4.1 Overview automation block: admin-only `recommender_model_retired` (`{model}` or null); retired-model list entries gain `kind` and include non-archived orchestrators in the caller's scope
- [x] 4.2 Tests: admin sees retired recommender, healthy → null, non-admin → null, orchestrator listed and dropped after migrate

## 5. Frontend

- [x] 5.1 Types + API hooks: admin settings read/update, `changeOrchestratorModel`, migrate response with orchestrator ids, retired-list `kind`, `recommender_model_retired`
- [x] 5.2 Admin page "Recommender model" card (`id="recommender-model"`): effective model + source, non-retired select, Save with progress/error, retired warning; admin-only
- [x] 5.3 `HealthSection`: recommender-retired warning with link to the Admin card (counts against "All healthy"), orchestrators labelled in the retired list, migrate covers both
- [x] 5.4 Orchestrator detail `ModelSwitcher` (retired not selectable, read-only when archived/not actable, progress/error)
- [x] 5.5 Tests: Admin card (select excludes retired, save PUT, error, retired warning, hidden for non-admin), Health warning + orchestrator listing/migrate, orchestrator switcher (change, read-only, error)

## 6. Verify

- [x] 6.1 Start a throwaway Postgres on `localhost:5435` (`cadence/cadence`, db `cadence_test`); `cd backend && uv run ruff check . && uv run mypy src/cadence && uv run pytest`; stop the container afterwards
- [x] 6.2 `cd frontend && npx vitest run && npx tsc -p tsconfig.app.json --noEmit`
- [x] 6.3 `openspec validate add-admin-model-settings`; leave changes uncommitted
