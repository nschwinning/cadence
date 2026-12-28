# Design

## Context

- The live rules are in `_tick_session` (`strategy_bots/service.py`). The parts that calculate are
  already pure and reusable: `Strategy.evaluate`, `registry`, `presets`, `atr` and `plan_entries` in
  `sizing.py`, and `take_profit_stop_loss_reason` in `engine.py`. `ExecutionEngine` is tied to the
  broker, the order journal and the database, so a simulation cannot use it.
- Live bots check every 5 minutes on the latest 5-minute bar. `BOT_BAR_FRESHNESS_MINUTES` is 10, so
  they would treat an hourly or daily bar as stale.
- Backend jobs run in threads of one uvicorn process. QA runs on a Raspberry Pi.
- Measured on the development Mac (not the Pi): evaluating all 28 presets on 100 stocks for one
  year of 5-minute bars takes about 42 minutes, of which `trend_confirmation_cadence` alone takes
  27. Most presets take seconds. The figures cover the signal calculation only.
- One stock-year of 5-minute bars is at most about 19,700 regular-hours bars.
- Alpaca documents history since 2016 and 200 historical calls per minute on the free plan. Checked in
  QA on 2026-12-23 for AAPL, JNJ, BRK.B and SPY (`backend/scripts/check_price_history.py`):

  | Feed | 5-minute and hourly bars | Daily bars |
  |---|---|---|
  | IEX | from 2020-07-27 | from 2020-07-27, SPY from 2018-11-01 |
  | SIP | from the first days of 2016 | from 2016-01-04 |

  The response has `bars` (a list per symbol) and `next_page_token`; each bar has `t` (UTC start),
  `o`, `h`, `l`, `c`, `v`, `n` and `vw`. Bars outside regular hours are included. The rate-limit
  header confirms 200 calls per minute.

## Goals / Non-Goals

**Goals:**

- Results that a live bot could have achieved: no look-ahead, live rules, costs on every trade.
- No measurable effect on the live bots while a run is processed.
- One switch, in the backend, that keeps the feature out of PRD.

**Non-Goals:**

- A market-trend filter, short selling, custom strategy parameters, and letting the orchestrator use
  only presets that passed.
- Running live bots on hourly or daily bars. A good result there needs a follow-up change (signal
  bar size per bot and a matching freshness limit).
- Reproducing past live trades exactly.

## Decisions

### 1. Package layout

`cadence/backtests/` holds `constants.py`, `errors.py`, `models.py`, `bars.py` (download and
storage), `simulator.py` (pure), `metrics.py` (pure), `service.py`, `report.py`, `worker.py` (the
process entry point) and `background.py` (queue). The router is `api/routers/backtests.py`.

### 2. The switch

`BACKTESTS_ENABLED: bool = False` in `config.py`. A router-level dependency answers 404 while it is
off. `EnvironmentStatus` gains `backtests_enabled`, which the sidebar and the backtest routes read
through the existing `useEnvironment` hook. A separate frontend build variable was rejected: the two
could disagree.

### 3. A separate low-priority process per run

A single-worker thread takes the next queued run and starts `python -m cadence.backtests.worker
<run_id>` with `nice 15`, then waits for it. The worker opens its own database session, resolves the
owner's keys itself, uses the normal logging setup and writes progress to the run row. Cancelling
ends the process. The startup reaper marks unfinished runs as failed.

*Alternative:* a thread, as other jobs do. Rejected: Python threads share one interpreter lock, so a
long calculation would slow down the API and the 5-minute bot checks.

### 4. Simulation steps

`simulate(config, bars, segment)` is a pure function over time-ordered bars. For each moment at
which at least one stock's bar ends:

1. Fill orders decided earlier at the open of that stock's new bar: sells first, then buys. A buy is
   reduced to the whole shares the cash still covers.
2. On hourly and daily bars, check take-profit and stop-loss against the bar's range.
3. Update values and the peak; when the drawdown limit is reached, sell everything and stop.
4. Exits in alphabetical order: take-profit/stop-loss on the close (5-minute bars), then the
   strategy's exit signal.
5. Entries through `plan_entries`, with the starting capital as budget and with expected proceeds of
   the exits of the same step counted as cash.

Orders from steps 3 to 5 fill at each stock's next regular-hours bar. Slippage and fee apply to
every fill. Bars outside regular hours stay in the look-back window, as they do live, but trigger no
decision or fill.

The live tick is not refactored to share this loop. It mixes in the journal, the broker and blocked
exits, and changing it would put live trading at risk. Instead a parity test feeds the same bars to
`_tick_session` (with the stub broker) and to the simulator and compares the decisions.

### 5. Take-profit and stop-loss on longer bars

Live checks happen every 5 minutes whatever the signal's bar size. Checking an hourly or daily bar
only at its close would let a 1% stop-loss turn into a much larger loss than live. The bar's high
and low approximate the 5-minute checks without loading 5-minute bars for every run. When both
thresholds lie inside one bar, the order is unknown, so the worse outcome is assumed.

### 6. Selection and test period

Trading days are split by the chosen share (default 70/30). Each combination is simulated twice with
fresh capital; bars before each start are used for look-back only. Ranking uses the selection
return. Two separate simulations were preferred over cutting one in half, because a drawdown stop in
the first part would leave nothing to test.

### 7. Buy-and-hold

Equal-weight: the capital is divided equally over the run's stocks and bought at each one's first
open in the period, with the same costs, and fractional shares. SPY is handled the same way. Both use
Alpaca bars from the run's feed. The stored index closes (`BenchmarkPrice`) are not used, because
their history may not reach back far enough.

### 8. Storing bars

Table `historical_bar_days`: one row per symbol, bar size, feed and trading day, with arrays for
time, open, high, low, close and volume. A second table records which date range has been requested,
so a day without trades is not requested again. Rows per day instead of per bar avoid about two
million rows per 100 stocks and year and make coverage checks simple.

Before reuse, the oldest stored close of each stock is compared with a fresh request. A difference
above 0.5% means the split adjustment has changed; that stock's bars are then downloaded again.

The loader uses the multi-symbol endpoint `GET /v2/stocks/bars` with `adjustment=split`, an explicit
feed and `next_page_token` paging. It sends at most 60 requests per minute and waits after a 429.
It sits behind a `HistoricalBars` protocol, with a stub that returns seeded, repeatable price series
for DEV and tests. During the run bars are read month by month, so memory does not grow with the
period.

`scripts/backup-cadence.sh` gets `--exclude-table-data` for both tables: the bars can be downloaded
again and would only enlarge every backup.

### 9. Result tables

- `backtest_runs`: owner, status, step, progress, error, frozen settings (JSON), notes on missing
  stocks and coverage (JSON), buy-and-hold figures (JSON), times.
- `backtest_results`: run, preset, bar size, segment (`selection` or `test`), figures, daily values
  (JSON).
- `backtest_trades`: result, stock, entry and exit time and price, quantity, reason, cost, result;
  indexed by result and stock.

Deleting a run removes its results and trades through cascades.

### 10. API

`POST /backtests` (202), `GET /backtests`, `GET /backtests/options` (defaults and limits),
`GET /backtests/{id}`, `GET /backtests/{id}/results/{result_id}`,
`GET /backtests/{id}/results/{result_id}/trades?ticker=&limit=&offset=`,
`POST /backtests/{id}/cancel`, `DELETE /backtests/{id}`, `GET /backtests/{id}/report`.

### 11. Report

The ZIP is built on request from the stored results, so it always matches the views and needs no
storage. Contents: `report.md`, `settings.json`, `results.csv`, `trades.csv`, `daily_values.csv` and
`data_coverage.csv`. Times are UTC in ISO format, returns are fractions and the column names carry
the unit. The frontend downloads it through the signed-in API client, because a plain link would not
send the user's token. PDF and Excel were rejected: harder to analyse and a new dependency.

### 12. Defaults and limits

Last full year, starting capital 10,000, IEX, 70/30, fee 0 bps, slippage 3 bps (the figure measured
for the Donchian bots in QA), sizing from the current `BOT_*` settings. The work limit counts bar
evaluations (presets × stocks × bars) and starts at 60 million, just above all presets on 100 stocks
for one year of 5-minute bars. It is a setting, to be adjusted after measuring on the Pi.

## Risks / Trade-offs

- **IEX history starts on 2020-07-27** (task 1.1) → enough for the default period, which stays the last
  full year. A run that starts earlier reports each stock's real start; SIP covers the years from 2016.
- **IEX bars come from a small share of trades**, so opens, highs and lows can differ from the real
  market → SIP is selectable to cross-check a promising result.
- **Survivorship bias**: only today's stocks are tested → stated with every result; the equal-weight
  comparison carries the same bias, so the difference to it is the fairer figure.
- **Testing many combinations finds lucky ones** → ranking uses the selection period, the test
  result is shown next to it, and the notice warns about using the same test period repeatedly.
- **Fills are assumed**: next open plus fixed slippage. Real slippage varies → it is configurable
  and a run can be repeated with a higher value.
- **Hourly bars start on the full hour**, so the 9:00 bar can open before the 9:30 market open, and
  shortened trading days are treated as full ones → accepted for this version and stated in the
  report.
- **Long runs on the Pi** → progress, cancel and the work limit; the slow preset is visible in the
  progress step. Speeding up strategies is left out so they stay identical to live.
- **Database growth** → about 2 million bars per 100 stocks and year of 5-minute data, kept out of
  the backup.

## Migration Plan

1. Deploy with the migration; nothing changes while the switch is off.
2. Set `BACKTESTS_ENABLED=true` in QA's `.env` and recreate the backend.
3. PRD keeps the default. To roll back, turn the switch off; the tables can stay.

## Open Questions

None.
