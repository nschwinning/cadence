# Design

## Context

The evaluation is a separate feature: one agent (`assets/universe_agent.py`), one block in `assets/service.py`,
two routes, one table and one panel. Nothing else reads its result.

## Goals / Non-Goals

**Goals:**

- No code, table, route or text of the evaluation remains.

**Non-Goals:**

- Changes to "Recommend assets", the AI's summary of a rebalance or the summary of a stopped bot.
- Changes to the eligibility check of a single asset. It is also called "evaluation" in the code and stays.

## Decisions

### The table is dropped

The evaluations have no value without the panel, and the older version creates a new one by itself when the
page is opened. Keeping the unused table would only leave a model without a use.

### Older migrations stay as they are

Two earlier migrations change the table. They still run in order before the new one. The downgrade creates the
empty table again with its column `universe` and the rule of one row per universe, so that their downgrades
work too.

## Risks / Trade-offs

- **Crypto loses its only overall view** → accepted. It has few assets, and "Recommend assets" stays.
- **The older version cannot run on the new database** → its Assets page needs the table. A rollback starts with
  the downgrade.

## Migration Plan

1. One migration after `e9a1c3d5f7b0` drops the table.
2. A rollback runs the downgrade before the older version starts. The evaluations are lost and are created again
   when the page is opened.
