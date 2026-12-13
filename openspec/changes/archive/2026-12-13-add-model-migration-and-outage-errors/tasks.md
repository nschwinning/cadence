## 1. Broker fail-fast

- [x] 1.1 `broker/alpaca.py`: connect timeout `(5, 30)` on `_request`; module-level per-base-URL cool-down (30 s) opened on connect failure/timeout only, closed on success; fast-fail `ConnectionError` while open
- [x] 1.2 Tests: second call within window makes no network call; reopens after window; HTTP 4xx/5xx does not open it; stub broker unaffected

## 2. Retired models + change/migrate (backend)

- [x] 2.1 `paper_trading/constants.py`: `RETIRED_AI_MODELS` (contains `GPT_5_MINI`); assertion/test that the configured default is not retired
- [x] 2.2 Schemas: `ModelCatalogEntry.retired`; `SessionModelChangeRequest`, `ModelMigrateRequest/Response`
- [x] 2.3 `paper_trading/service.py`: `change_session_model` (404/422/archived rejected), `migrate_models(from, to)` owner-scoped; reject retired target; build rejects retired model
- [x] 2.4 Router: `PUT /paper-trading/sessions/{id}/model`, `POST /paper-trading/models/migrate`; catalog returns `retired`
- [x] 2.5 Tests: change, retired target 422, archived rejected, unknown 404, past events keep model, bulk migrate incl. untouched others/empty, ownership scoping, build with retired model rejected

## 3. Dashboard health data + degradation (backend)

- [x] 3.1 `dashboard/service.py` + schema: `failing_sessions` (latest rebalance event per active session is failed), `retired_model_sessions`; owner-scoped
- [x] 3.2 `broker_reachable` flag; when false skip live valuation and use latest snapshot value (cost fallback); `market_open` fallback unchanged
- [x] 3.3 Tests: failing listed with error/model, recovered not listed, retired listed, outage returns quickly with snapshot values and `broker_reachable=false`, normal path unchanged

## 4. Frontend error states

- [x] 4.1 `api/client.ts` timeout 20 s; `main.tsx` QueryClient `retry` ≤1, never for 4xx
- [x] 4.2 `describeRequestError` helper + shared `QueryErrorState` (Retry → `refetch`); apply on dashboard, session detail, portfolios, bots, admin pages replacing spinner-only loading
- [x] 4.3 Dashboard "Broker unreachable — showing last known values" banner from `broker_reachable`
- [x] 4.4 Tests: timeout/network/server/401 classification, retry button refetches, banner shown/hidden, spinner replaced by error

## 5. Frontend model migration UI

- [x] 5.1 TS types (`retired`, overview additions); API fns `changeSessionModel`, `migrateModels`
- [x] 5.2 Session detail model switcher (retired disabled, archived hidden, progress/error handling)
- [x] 5.3 `HealthSection`: rebalance-failures and retired-model lists, "Migrate to…" bulk action, healthy only when all clear
- [x] 5.4 Tests for the above (all-healthy still works, failing + retired scenarios, migrate flow refetches overview)

## 6. Verify

- [x] 6.1 `cd backend && uv run ruff check . && uv run mypy src/cadence && uv run pytest`
- [x] 6.2 `cd frontend && npx vitest run && npx tsc -p tsconfig.app.json --noEmit`
- [x] 6.3 `openspec validate add-model-migration-and-outage-errors`; leave changes uncommitted
