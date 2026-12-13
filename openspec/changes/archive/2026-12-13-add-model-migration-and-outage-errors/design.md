## Context

- `AlpacaBroker._request` uses `timeout=30` and there is no cross-call memory, so one outage costs 30 s per call; `compute_session_value` is best-effort per session but sequential, so the overview takes minutes. The frontend `apiClient` has no timeout and `new QueryClient()` retries 3× with backoff, so the existing "Overview unavailable" alert only appears after the backend gives up — in practice never.
- A session freezes `model` (string column, enum-validated) at build. `AIModel.GPT_5_MINI` must remain a member: existing sessions, events and the `server_default` reference it.
- Failed rebalances already store `AIPortfolioEvent.status='failed'` with `error`; the dashboard only counts them.

## Decisions

1. **Retirement is a server-side constant, not auto-detected.** `RETIRED_AI_MODELS: frozenset[AIModel]` in `paper_trading/constants.py`; catalog entries gain `retired: bool`. Auto-detecting from provider errors is brittle (error text varies via LiteLLM) and would mutate behavior on transient failures. Marking a model retired is a one-line deploy. The configured default model must not be retired (startup/test assertion).
2. **Change = update `session.model` only.** Mirrors `change_session_benchmark`: 404 unknown session, 422 for a model outside the catalog or retired target, no effect on trades/positions/snapshots. Past events keep their recorded `model`, so attribution stays truthful; sessions' later runs are attributed to the new model. Archived sessions are not migratable (409/422 — they never run).
3. **Bulk migrate is owner-scoped.** `POST /models/migrate {from_model, to_model}` updates the caller's non-archived sessions currently on `from_model` (admin "All users" scope follows the existing ownership dependency conventions) and returns the migrated session ids. `from_model` may be any catalog member; `to_model` must be non-retired and differ from `from_model`.
4. **Circuit breaker in the broker adapter.** Connect timeout 5 s / read 30 s (`timeout=(5, 30)`; account probe keeps 10 s). On `ConnectionError`/connect-timeout the adapter records `unreachable_until = now + 30 s` (module-level, per base URL); while open, `_request` raises `ConnectionError("Alpaca unreachable (recent connection failure)")` immediately. Any success closes it. HTTP errors (4xx/5xx) do NOT open it. Offline stub broker unaffected.
5. **Overview degradation.** `compute_session_value` already falls back per quote failure; the dashboard additionally probes reachability once per overview (the existing market-clock call; failure ⇒ `broker_reachable=false`) and, when false, skips live valuation and uses each session's latest snapshot value (cost fallback), labelled via `broker_reachable`. The existing "defaults to OPEN on clock failure" behavior for `market_open` is kept.
6. **Frontend error classification.** A small `describeRequestError(error)` helper maps axios errors to `{kind: 'timeout'|'network'|'server'|'unauthorized', title, hint}`; a shared `<QueryErrorState error onRetry>` renders it with a Retry button (calls `refetch`). `apiClient.timeout = 20_000`; `QueryClient` default `retry: 1` (queries) with 4xx never retried. Pages that currently render only a spinner on `isPending` (dashboard, session detail, bots, portfolios, admin) switch to `isPending → spinner`, `isError → QueryErrorState`. Spinner never outlives timeout+1 retry (~40 s).
7. **Health data in the overview.** `AutomationSummary` gains `failing_sessions` (active sessions whose most recent rebalance event is `failed`: session id/label, model, `model_retired`, error, time) and `retired_model_sessions` (active sessions on a retired model: id/label/model). Derived with one query for latest rebalance event per active session; owner-scoped like the existing counts. A session can appear in both lists.

## Risks / Trade-offs

- A 30 s breaker could hide a brief recovery for up to 30 s — acceptable; the next call after the window re-probes.
- Retired set drifts from provider reality until someone edits it; the failing-sessions list is the backstop (it shows the provider error even when the model is not yet marked retired, and the single-session model switcher works for any catalog model).
- Retry=1 slightly reduces tolerance for flaky networks; the Retry button covers it.

## Migration Plan

No DB migration. Deploy backend + frontend together. Then on QA/PRD: open Health → "Migrate to…" for the retired-model sessions (or per-session switcher), and update `RECOMMENDER_MODEL`/gateway aliases in env separately.

## Open Questions

None blocking. Assumed: migration target chosen by the user at migration time (no automatic replacement mapping).
