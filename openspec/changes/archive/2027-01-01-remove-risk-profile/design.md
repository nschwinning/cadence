# Design

## Context

The risk profile is stored in three places: `portfolios.risk_profile`, the session's metadata and the build
event's `request_payload`. A rebalance reads it from the metadata and fills `{risk_profile}` in the prompt.
The prompts are stored in `rebalance_prompt`. All seeded versions (1 to 7, and version 1 for crypto) contain the
placeholder in the input and one sentence about it in the instructions. Every session keeps the version it was
built with, and the version also decides which signals it gets.

## Goals / Non-Goals

**Goals:**

- No portfolio, old or new, is traded with a risk profile.
- Every session keeps its prompt version and its signals.

**Non-Goals:**

- Changes to guardrails, stop-loss, churn control or the risk settings of bots.
- Other changes to the prompts.

## Decisions

### The stored prompts are edited once

The migration removes the words from every stored version:

- `for a {risk_profile} long-only` becomes `for a long-only`, and the same for `for the …` in the crypto prompt.
- The sentences "Weight any crypto according to the portfolio's risk profile." and "Weight the sleeve
  according to the portfolio's risk profile." are removed.

Stored versions are otherwise never changed. The alternative is a new version without the words for new
portfolios. Older sessions would then keep the setting, although nobody could see or change it any more. Moving
them to the new version instead would give them signals and instructions they were not built with.

If a version still contains `{risk_profile}` or "risk profile" afterwards, the migration stops and names it.
Otherwise the AI would read the bare placeholder.

### The stored values are deleted

The migration drops the column and removes the key from the sessions' metadata. The `request_payload` of build
events stays as it is, because it records what was requested. Reading it ignores the value.

### Old requests are accepted

The API ignores unknown fields in these requests, so a page that was loaded before the update can still build.

## Risks / Trade-offs

- **Conservative and aggressive portfolios change** → intended. Their limits stay the same. How much the
  word changed the AI's decisions was never measured.
- **Crypto loses its only hint about weighting** → the asset class limit of the guardrails controls the share of
  crypto where the user has set one.
- **Runs before and after the change are not fully comparable** → accepted. The run history keeps the version
  number, and the date of the update separates them.

## Migration Plan

1. One migration after `a2c4e6f8b0d1`. It runs in one transaction, so a stop changes nothing.
2. The downgrade puts the words back into the prompts and adds the column without values. The older version then
   treats every existing portfolio as balanced. The values are lost.
3. A rollback runs the downgrade before the older version starts.
