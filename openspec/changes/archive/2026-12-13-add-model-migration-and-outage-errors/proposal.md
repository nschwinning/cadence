# Migrate portfolios off retired AI models and fail loudly when the broker is unreachable

## Why

Two operational gaps surfaced right after the Alpaca outage. (1) While Alpaca was unreachable the dashboard sat on "Loading overview…" for minutes: every broker call waits up to 30 s to time out, the valuation repeats that per session, and the frontend has no request timeout and retries each failure, so the user never sees an error. (2) The AI provider retired `gpt-5-mini`; a session freezes its model at build time and there is no way to change it, so that portfolio's daily rebalance fails every day, and nothing on the dashboard says why.

## What Changes

- **Fail fast on a broker outage.** Alpaca HTTP calls get a short connect timeout and a process-wide circuit breaker: after a connection failure, further broker calls fail immediately for a cool-down window instead of each waiting out a timeout. Dashboard overview valuation degrades to each session's last end-of-day snapshot value and reports `broker_reachable: false`.
- **Bounded loading + clear errors in the frontend.** The API client gets a request timeout and a conservative retry policy; every dashboard/page query shows a distinct, actionable error state (broker unreachable / request timed out / server error) with a Retry button instead of an endless spinner. The dashboard shows a "Broker unreachable — showing last known values" banner when degraded.
- **Retired models.** The model catalog marks entries `retired` (`gpt-5-mini` is marked retired). Retired models stay valid for already-built sessions and history but cannot be chosen for a build or as a migration target.
- **Change a session's model.** New `PUT /paper-trading/sessions/{id}/model` (single) and `POST /paper-trading/models/migrate` (bulk: every active session of the caller on model X → model Y). Session detail gets a model switcher; the frozen-model rule becomes "frozen at build, changed only by an explicit migration"; past runs keep the model they actually ran on.
- **Health surfaces it.** The overview's automation summary lists active sessions whose latest rebalance failed (with error and model) and sessions still on a retired model. The Health section shows both with a link to the session and a "Migrate to…" action for retired-model sessions.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ai-paper-trading`: "Brokerage abstraction with paper/live and offline modes" (bounded timeouts + fail-fast during an outage), "AI model catalog" (`retired` flag), "AI runs execute on the session's frozen model" (changeable only via explicit migration); ADDED "Change a session's AI model" and "Migrate sessions off a retired model".
- `dashboard`: "Automation summary in the overview" (failing sessions, retired-model sessions); ADDED "Overview degrades when the broker is unreachable".
- `app-shell`: "Dashboard health section" (rebalance failures, retired models, migrate action); ADDED "Switch a session's AI model from the detail view" and "Bounded loading and actionable error states".

## Impact

- Backend: `broker/alpaca.py` (timeouts, circuit breaker), `paper_trading/constants.py` (retired set), `paper_trading/service.py` (change/migrate ops, retired rejection on build), `api/routers/paper_trading.py` + `api/schemas.py` (catalog `retired`, two endpoints), `dashboard/service.py` (+ schema: `broker_reachable`, `failing_sessions`, `retired_model_sessions`). **No migration** — `model` is a non-native string column and `gpt-5-mini` stays an enum member.
- Frontend: `api/client.ts` (timeout), `main.tsx` (QueryClient retry), shared error-state component, `DashboardPage`, `HealthSection`, session detail model control, TS types.
- Out of scope: the asset recommender's `RECOMMENDER_MODEL` (separate env setting, still `gpt-5-mini` in the example envs — operator must change the env/gateway mapping), the bot orchestrator's model, auto-detecting provider deprecations.
