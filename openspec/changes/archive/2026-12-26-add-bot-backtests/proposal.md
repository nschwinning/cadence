# Proposal

## Why

The strategy bots lose money in QA: over 580 closed round trips only 27% were winners, where about
44% was needed to break even, and the average trade lost 21 bps after a median hold of 50 minutes.
The likely cause is that 5-minute signals flip too often, but the only way to test another preset
or bar size today is to run it live on the paper account for weeks. A backtest answers the same
question from historical prices before any capital is assigned.

## What Changes

- New **Backtests** area for strategy bots: start a run, follow its progress, compare the presets
  and bar sizes in it, and open one result to see its equity curve and individual trades.
- A run replays Cadence's own bot presets on historical bars, with the live bots' sizing,
  take-profit, stop-loss, drawdown stop and entry order.
- Bar sizes 5 minutes, 1 hour and 1 day can be compared side by side in one run.
- Every trade pays a configurable fee and a price loss (slippage) per side, 3 bps by default.
- Results are compared with buying and holding the same stocks, and with SPY.
- Each run is split into a selection period, used for ranking, and a later test period that is
  reported separately and never used for ranking.
- Historical bars come from Alpaca, split-adjusted, from the IEX feed by default or SIP as a
  cross-check. They are downloaded once and kept in the database.
- **Report download**: each finished run can be downloaded as a ZIP with a readable summary and CSV
  files for offline analysis.
- New setting `BACKTESTS_ENABLED`, off by default and turned on only in QA. While it is off the
  menu entry is hidden and the backtest API answers 404.
- Results carry a notice on what they cannot show, mainly survivorship bias.

Not part of this change: a market-trend filter, short selling, custom strategy parameters, limiting
the orchestrator to presets that passed a backtest, and running live bots on hourly or daily bars.

## Capabilities

### New Capabilities

- `bot-backtests`: running strategy-bot presets on historical bars, the simulation and cost rules,
  the comparison of results, the stored historical bars, and the downloadable report.

### Modified Capabilities

- `deployment-environment`: the reported environment also says whether backtests are enabled.
- `app-shell`: a Backtests navigation entry and its views, shown only when backtests are enabled.

## Impact

- **Backend**: new package `cadence/backtests/`, a router under `/api/v1/backtests`, new schemas,
  three settings in `config.py`, one field on `GET /api/v1/system/environment`. The strategies, presets
  and sizing functions are reused unchanged; live bot behaviour does not change.
- **Database**: one additive migration with new tables. They also exist in PRD but stay empty there.
- **Frontend**: new pages, API hooks and types, a sidebar entry, three routes.
- **Operations**: `BACKTESTS_ENABLED` in `docker-compose.yml` and `.env.example`; the backup script
  leaves out the stored bars, which can be downloaded again; README and `docs/environments.md`.
- **External**: more historical-data calls to Alpaca with the user's own keys, throttled so the live
  bots keep their share of the call limit. No new dependency.
