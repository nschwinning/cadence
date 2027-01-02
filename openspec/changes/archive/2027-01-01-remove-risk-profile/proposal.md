# Proposal

## Why

The build form of an AI portfolio asks for a risk profile: conservative, balanced or aggressive. It promises
more than it does. The choice only puts one word into the AI's prompt and into the portfolio's name. The limits
that really control risk are the guardrails, the stop-loss and the churn control.

## What Changes

- The choice "Risk profile" disappears from the build form, and the entry disappears from the portfolio's page.
- The AI is no longer told a risk profile when it rebalances. This also applies to existing portfolios.
- New portfolios get a name without the prefix, for example "Jolly Wozniak". Existing names stay.
- **BREAKING (API):** `risk_profile` is removed from the responses for portfolios, and it is ignored in requests
  that build or create one.
- The stored values are deleted.
- Guardrails, stop-loss, churn control and the risk settings of bots stay unchanged.

Existing portfolios that were built as conservative or aggressive may be traded slightly differently from their
next rebalance on. For balanced portfolios hardly anything changes.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ai-paper-trading`: a build has no risk profile, and the stored prompts no longer name one.
- `daily-rebalancing`: a rebalance no longer uses a risk profile.
- `portfolios`: a portfolio has no risk profile.
- `app-shell`: lists and details no longer show it.

## Impact

- **Database:** one migration edits the stored prompt versions, drops `portfolios.risk_profile` and removes the
  value from the sessions' metadata.
- **Backend:** `portfolios`, `ai_portfolio` (build, rebalance, agent), the name generator, the API schemas.
- **Frontend:** the build form, the portfolio's page and the types.
- **Order:** after `remove-universe-evaluation` and before `add-smallcap-universe`.
