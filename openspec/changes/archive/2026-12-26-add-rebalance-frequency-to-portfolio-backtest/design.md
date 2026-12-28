# Design

## Context

The worker calculates the indicators of all stocks for every decision day, keeps them in memory, and
then runs the eight simulations one after the other. With about 120 monthly decisions this is cheap.

Measured on a development machine with 130 made-up stocks from 2017-02-01 to 2026-12-23:

| | Monthly | Weekly | Daily |
|---|---|---|---|
| Decision days | about 120 | 517 | 2,488 |
| Indicators, 0.26 s per day | about 0.5 min | about 2 min | about 11 min |
| Memory if all days are kept, 0.4 MB per day | about 50 MB | about 200 MB | about 1 GB |
| One simulation | 0.05 s | – | 0.6 s |

The last recorded run in QA took 4 min 21 s, downloads included. How much of that was indicators is
not known.

## Goals / Non-Goals

**Goals:**
- Compare the schedules with everything else equal.
- Do not keep the indicators of all decision days in memory.

**Non-Goals:**
- Finding the best schedule automatically.
- Making the indicators faster. The live code uses the same functions.

## Decisions

### Fixed simulations instead of a choice in the form

A schedule field would let the user start one run per schedule and keep the best. Fixed simulations
in every run always show all three side by side, on the same stocks and period. *Alternative:* a
field. Rejected for that reason, and because a run would then need its own meaning of "default
settings" for the decision checks.

### Only the two live versions

Rules-based portfolios exist with and without indicators, so only these two are compared. The broader
and shorter look-back variants answer another question (does the result depend on exact numbers?).

### The decision checks stay monthly

They were fixed before the first run. Changing their basis now would adjust them to a known result.

What makes another schedule worth offering is fixed here, before the first comparison: it must return
more than monthly, for the same version, in both halves of the period and at 10 bps slippage. The
page and the report state this next to the figures. It is not a seventh check, and passing it only
allows a separate change for live portfolios.

### Same rules and limits for all schedules

The ranking still leaves out the latest month, and the drift band of 2 percentage points and the
minimum trade of 100 USD still apply. A daily schedule therefore does not trade daily; it reacts to
broken trends and lost ranks sooner. The equal-weight comparison stays monthly, so there is one
yardstick.

A week is an ISO week in New York time, and the names come from `RebalanceCadence`, as in the live
scheduling. A later live option would then follow the schedule tested here.

### All simulations advance together

The worker walks once through the trading days. For each decision day it calculates the indicators
once, lets every simulation that is due decide, and then drops them. Daily decisions include all weekly and monthly ones, so the extra schedules share
their indicators.

A simulation therefore becomes an object that is advanced day by day, instead of a function that runs
through the whole period. The trading logic itself does not change; the results of the eight existing
simulations must stay exactly the same, which a test proves. Decisions hold references to the
indicators, so only the monthly variants keep them, already converted to the stored form.

*Alternatives:* keep all indicators in memory (about 1 GB, too much next to live trading); calculate
them again for each simulation (several times the run time); calculate indicators only for held and
high-ranked stocks (faster, but it changes the rules module that live portfolios use).

The step text shows the month being processed, and cancelling is checked on every decision day, as
today. Results are stored at the end of the walk.

Measured after the change, with the real worker job, 130 made-up stocks and the default period
(2017-02-01 to 2026-12-23) on the development machine: 12 min 31 s, of which 35 s were for loading
prices. Memory rose evenly from 255 MB in July 2017 to 377 MB in July 2026, about 7 MB per half-year.
Kept indicators would add about 50 MB per half-year. The rise comes mostly from the results that wait
to be stored: read back from the database, the rankings take about 57 MB and the orders about 28 MB.

### Nine new series

`PortfolioSeries` gets `main_weekly`, `main_daily`, `without_indicators_weekly` and
`without_indicators_daily`, and at 10 bps the same four plus `without_indicators_10bps`.
`main_10bps` already exists. One table maps each series to its variant, schedule and slippage.

The database column holds 18 characters and the longest new name has 31, so a migration lengthens
it. No stored value changes.

### No rankings for weekly and daily

Daily rankings of 130 stocks would be about 320,000 rows per simulation. Orders already carry the
reason with the rank or the failed check, so the new simulations store orders and daily values only.

### A separate list in the API

The result gets `schedules`: version, schedule, figures, and the return at 10 bps. It has no daily
values, which would add about 22,000 value pairs to each page load without being shown. `series`
keeps its eight entries, so the existing tables and the chart do not change. The list is empty when a
run lacks the new series. The figures are read from the stored results, as today.

There is no new chart. The daily values are in the ZIP. A chart can be added if the table raises the
question of when the schedules differ.

## Risks / Trade-offs

- [A run in QA takes much longer and blocks the queue] → 12 min 31 s in total on a
  development machine, possibly more in QA. The process keeps its low priority and can be cancelled;
  the run time is recorded in the QA check.
- [One of three schedules looks best by luck] → the condition above is fixed in advance and shown with
  the figures; both versions are shown, so a result that holds for only one is visible.
- [Costs are underestimated for frequent trading: orders right after the open can cost more than 3
  bps] → return at 10 bps for every row.
- [Taxes on more frequent sales are not included] → the same as today; not relevant for paper trading.
- [The survivorship bias affects all schedules] → they use the same stocks, so comparing schedules
  suffers less from it than comparing with SPY. The existing limits stay with every result.
- [Restructuring the simulator changes existing results] → a test compares the eight series before
  and after.

## Migration Plan

1. Deploy to QA with the migration.
2. The user starts one run with default settings and checks the comparison.

Rollback: delete the portfolio runs made with this release, downgrade the migration and deploy the
previous release. The previous release cannot read the new series, and their names do not fit the
shorter column.

## QA Result

Run `2b014c53-1e58-4dc3-b9b7-40013f1821bd` on 2026-12-25, default settings (2017-02-01 to 2026-12-24, SIP,
130 stocks), 43 min 17 s. The market was closed, so the effect on live trading was not observed. As in the
run before, 4 of the 6 checks passed (not passed: both halves, broader variant).

| Version | Schedule | Return | First half | Second half | Return at 10 bps | Condition |
|---|---|---|---|---|---|---|
| With indicators | Monthly | 427.83% | 111.39% | 149.70% | 409.63% | – |
| With indicators | Weekly | 441.88% | 119.50% | 146.87% | 420.00% | not met (second half) |
| With indicators | Daily | 496.18% | 125.63% | 164.23% | 484.40% | met |
| Without indicators | Monthly | 811.94% | 193.47% | 210.75% | 787.91% | – |
| Without indicators | Weekly | 588.53% | 158.62% | 166.24% | 564.50% | not met |
| Without indicators | Daily | 690.65% | 184.41% | 177.99% | 676.17% | not met |

Only daily with indicators meets the condition. Its lead is weak evidence:

- It comes from 2026. At the end of 2025 the daily portfolio was worth 7% less than the monthly one; at the
  end of the run it was worth 13% more. Without its three best months it would be 7% behind.
- The lead is 1.2 percentage points per year (log returns, t = 0.5). Resampling the monthly differences in
  blocks of six gives a 90% range from 28% less to 76% more final value.
- Without indicators, both faster schedules returned less than monthly.
- Monthly without indicators still returned the most of all six.
