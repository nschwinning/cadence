# Proposal

## Why

The Assets page shows an AI evaluation of each universe with strengths, concerns and suggestions. It helped
while the universe was put together by hand. Now the monthly update keeps the stock universes balanced by
sector, so the evaluation only costs AI calls and space on the page.

## What Changes

- The panel with the AI evaluation disappears from the Assets page, for all universes including Crypto.
- **BREAKING (API):** `GET /assets/universe-evaluation` and `POST /assets/universe-evaluation/refresh` are
  removed.
- The stored evaluations are deleted together with their table.
- Texts that name the evaluation, such as the warning about a retired recommender model, no longer do.
- "Recommend assets", the discovery of emerging companies, the sector chart and the eligibility criteria of an
  asset stay unchanged. No portfolio or bot ever used the evaluation, so trading does not change.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `assets`: the requirements for the AI evaluation are removed.
- `app-shell`: the panel is removed; the Crypto view, the empty universes and the admin card no longer
  mention it.
- `admin-settings`, `dashboard`: the recommender model is no longer used for an evaluation.
- `api-credentials`, `ai-paper-trading`: the evaluation is no longer a shared job.
- `authentication`: the evaluation is no longer an action for administrators.

## Impact

- **Database:** one migration drops `asset_universe_evaluation`.
- **Backend:** `assets` (agent, service, model, error), its router and schemas, the list of admin routes.
- **Frontend:** the panel, its API client and types, texts on the Admin page and in the Health section.
- **Running cost:** fewer AI calls on the platform keys.
- **Order:** before `add-smallcap-universe`, whose texts no longer mention the evaluation.
