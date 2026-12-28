# Design

## Context

- AI portfolios store their cadence as the session's `schedule_mode`. The build flow maps
  `RebalanceCadence` to it, `rebalance_due` in `ai_portfolio/scheduling.py` decides whether a session is
  due, and the session read model returns `rebalance_cadence`.
- Rules-based portfolios use the same build flow and the same daily trigger. Only the build endpoint sets
  the cadence to monthly.
- Churn control is on by default for rules-based portfolios and holds back sales of positions younger
  than 5 days, including complete sales. The backtest has a drift band and a minimum trade, but no
  holding period.
- The schedule comparison in QA (run `2b014c53`) is recorded in the design of
  `add-rebalance-frequency-to-portfolio-backtest`. The user decided to offer all three schedules for
  paper trading.

## Goals / Non-Goals

**Goals:**

- Daily, weekly and monthly rules-based portfolios that decide on the same days as the backtest.
- No "experiment" wording in the app and the current documentation.

**Non-Goals:**

- Changing the schedule after the build.
- Offering rules-based portfolios with live money, or by default.

## Decisions

### Reuse the AI cadence

`RulesPortfolioBuildRequest` gets `rebalance_cadence: RebalanceCadence`, and the endpoint passes it on.
Nothing else in the backend needs to know the schedule. A separate type for rules would only repeat the
same three values.

### Monthly is the default

The API default is monthly, so existing clients get the same portfolio as before. The form preselects
monthly, because it can be submitted with defaults everywhere else, and it is the schedule the six
backtest checks used. The AI form keeps its required choice without preselection.

### No holding period by default

The default of `churn_min_holding_days` for rules-based portfolios becomes 0, for every schedule. With 5
days, a daily portfolio would keep a stock that lost its trend for up to a week, which the backtest never
did. Weekly and monthly portfolios are hardly affected: only the first rebalance after a build can fall
within 5 days of the first purchases. One default for all schedules is easier to understand than one that
changes with the schedule. The user can still set a holding period.

`useSharedBuildSettings` takes the initial holding period from the form, so the AI form keeps 5 days.

### Wording

- The dialog label becomes "Technical rules". Its hint no longer says "once a month". The amber note is
  removed without a replacement.
- The rules form states the chosen schedule in its description, for example "trades every trading day".
- The form keeps its sentences that compare both rule versions with the backtest, and the remark about
  the stop-loss. They help to choose and are no warning. They were written for monthly rebalancing, so
  they are checked against the QA report for all three schedules and corrected if one does not hold.
- The README says as a fact that the rules passed 4 of 6 checks with monthly decisions, and names the
  result of the schedule comparison in one sentence.
- Archived changes and design records keep their wording, because they describe past decisions.

### Correcting the change that is not archived yet

`add-rules-based-portfolios` creates the main spec of `rules-based-portfolios`. Its Purpose says
"rebalanced monthly", and a scenario title in `deployment-environment` says "QA with the experiment". A
later delta cannot change a Purpose, and a delta that renames a scenario counts as dropping it. Both texts
are therefore corrected in that change before it is synced. Its behaviour does not change.

## Risks / Trade-offs

- [Daily portfolios load about 13 months of prices for all stocks every trading day, about four Alpaca
  requests per portfolio] → This is far below the limit of 200 requests per minute. AI portfolios and
  bots already make more.
- [Frequent trading costs more with real spreads than in paper trading] → Paper only; the backtest shows
  the results at 10 bps slippage.
- [Someone reads the three schedules as equally well tested] → The README states which schedule the checks
  used. The user does not want a warning in the app.
- [A manual "Rebalance now" counts as the rebalance of the week or month] → Same as for AI portfolios; no
  change.

## Migration Plan

Deploy backend and frontend together. No migration and no new setting. Existing rules-based portfolios
have a stored schedule and stored churn values, so they do not change. After a rollback, portfolios built
with a daily or weekly schedule keep it, because the due check already supports it.

## Open Questions

None.
