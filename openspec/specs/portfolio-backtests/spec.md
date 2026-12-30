# portfolio-backtests Specification

## Purpose

Replay the portfolio rules on past daily prices of all eligible stocks with realistic costs, compare
them with SPY and with holding the same stocks, and state whether they pass the fixed decision checks.

## Requirements

### Requirement: Starting a portfolio backtest

A user SHALL be able to start a portfolio backtest by choosing a period, a starting capital, the fee and
slippage per side, and the price feed. By default the period SHALL run from the earliest allowed start to
the last completed trading day, with SIP prices, 10,000 USD, no fee and 3 bps slippage. The run SHALL use
all stocks of the chosen universe that are eligible when it is started and SHALL store them with its
settings.

#### Scenario: Run accepted

- **WHEN** a user starts a portfolio backtest with the default values
- **THEN** the system SHALL answer 202 with a queued run

#### Scenario: Missing Alpaca keys

- **WHEN** a user without Alpaca keys starts a portfolio backtest
- **THEN** the system SHALL refuse it, name the missing keys and create no run

### Requirement: Portfolio backtest validation

The system SHALL answer 422 with the reason, and create no run, when the period starts before 2017-02-01
with SIP or before 2021-08-02 with IEX, is shorter than 12 months or does not end before today, when the
capital is below 5,000 USD, or when fewer than 30 stocks of the chosen universe are eligible.

#### Scenario: Start without a year of history

- **WHEN** a user starts a portfolio backtest from 2016-06-01 with SIP
- **THEN** the system SHALL answer 422 and name 2017-02-01 as the earliest start

#### Scenario: Capital too small for the positions

- **WHEN** a user starts a portfolio backtest with 1,000 USD
- **THEN** the system SHALL answer 422 and name the minimum

#### Scenario: Universe too small

- **WHEN** a user starts a portfolio backtest on a universe with 12 eligible stocks
- **THEN** the system SHALL answer 422 and name the universe and the minimum of 30

### Requirement: Shared handling of backtest runs

Portfolio backtests SHALL follow the same rules as bot backtests for the `BACKTESTS_ENABLED` switch,
the shared queue, progress, cancelling, deleting, ownership, stored bars and the promise not to
affect live trading. They SHALL appear in the same run list, marked with their type.

#### Scenario: Switch is off

- **WHEN** `BACKTESTS_ENABLED` is off and a user starts a portfolio backtest
- **THEN** the system SHALL answer 404

#### Scenario: Bot backtest is running

- **WHEN** a user starts a portfolio backtest while a bot backtest is being processed
- **THEN** the portfolio backtest SHALL stay queued until the bot backtest has ended

### Requirement: Fixed variants

Every portfolio backtest SHALL simulate the same four variants, which the user cannot change:
- **main**: the portfolio rules as specified;
- **broader**: positions for 20% of the ranked stocks instead of 10%;
- **shorter look-back**: score from 126 instead of 252 trading days before the decision day;
- **without indicators**: both indicator checks count as passed, so only the ranking decides.

Everything else SHALL be the same in all four. No variant SHALL be marked as the best.

#### Scenario: All variants are reported

- **WHEN** a portfolio backtest has succeeded
- **THEN** it SHALL report the figures of all four variants, with the main variant first

#### Scenario: Variant without indicators

- **WHEN** a free position exists and the best-ranked stock not held closes below SMA200
- **THEN** the variant without indicators SHALL buy it and the main variant SHALL NOT

### Requirement: Monthly trading at the next open

The four variants and the equal-weight comparison SHALL be decided after the last close before the
period starts and after the last close of each month. Every simulation SHALL trade at the open of the
trading day that follows a decision. Sales SHALL be made before purchases. An order for a stock
without a bar that day SHALL be skipped and recorded.

#### Scenario: Month end

- **WHEN** the last trading day of a month is Friday the 29th and the next trading day is Monday the 1st
- **THEN** the ranking SHALL use closes up to Friday and all orders SHALL fill at Monday's open

#### Scenario: Later prices change

- **WHEN** all bars after a decision day are replaced by other prices
- **THEN** every decision up to that day SHALL stay the same

### Requirement: Live trading limits in the simulation

The simulated variants SHALL apply the default limits of live portfolios: a cash reserve of 1.5%, a
drift band of 2 percentage points and a minimum trade of 100 USD, with the same exemptions for new
and closed positions. Fractional shares SHALL be allowed. No take-profit, stop-loss or drawdown stop
SHALL be applied.

#### Scenario: Small drift

- **WHEN** a kept stock weighs 8.5% and its target weight is 7.7%
- **THEN** the simulation SHALL NOT trade it

#### Scenario: Large loss

- **WHEN** a held stock loses 40% within a month
- **THEN** it SHALL be held at least until the next monthly decision

### Requirement: Portfolio trading costs

Every simulated purchase and sale, including those of the comparisons, SHALL pay the run's fee and
slippage. The main variant and the equal-weight comparison SHALL also be simulated at 10 bps slippage.

#### Scenario: Purchase with slippage

- **WHEN** a stock opens at 100.00 and the slippage is 3 bps
- **THEN** a purchase SHALL be charged 100.03 per share

### Requirement: Portfolio comparisons

Each run SHALL report two comparisons with the same start, capital and costs: SPY bought once and
held, and all rankable stocks in equal weights, rebalanced on the same days as the variants. The
equal-weight comparison SHALL be free of the drift band and the minimum trade.

#### Scenario: Stock listed later

- **WHEN** a stock becomes rankable in 2021
- **THEN** the equal-weight comparison SHALL include it from the next monthly decision on

### Requirement: Portfolio figures

For each variant and comparison the run SHALL report the total return, yearly return, largest
drawdown and yearly volatility over the whole period, and the return in each calendar year and in
each half of the period. For each variant it SHALL also report the average number of positions,
the average share held in cash, the yearly turnover, the number of orders and the costs paid.

#### Scenario: Partial year

- **WHEN** a run starts on 1 July 2019
- **THEN** the figure for 2019 SHALL cover July to December and SHALL be marked as a partial year

### Requirement: Effect of the indicators

Each run SHALL show the main variant next to the variant without indicators with return, largest
drawdown, volatility, turnover and costs. This comparison SHALL be information and SHALL NOT be a
decision check.

#### Scenario: Indicators cost return but lower the drawdown

- **WHEN** the main variant returned 90% with a drawdown of 20% and the variant without indicators 120% with 35%
- **THEN** the result SHALL show both differences and SHALL NOT call either variant better

### Requirement: Decision checks on the return

Each run SHALL state for each of these checks whether it passed, with the compared figures:
1. main ahead of equal weights over the whole period;
2. main ahead of equal weights in both halves;
3. main ahead of SPY over the whole period.

"Ahead" SHALL mean a higher total return after costs.

#### Scenario: One half behind

- **WHEN** the main variant beats equal weights overall but not in the second half
- **THEN** check 2 SHALL be reported as not passed with both halves' returns

### Requirement: Decision checks on risk and robustness

Each run SHALL also state for each of these checks whether it passed, with the compared figures:
4. largest drawdown of main at most 10 percentage points deeper than that of equal weights;
5. main ahead of equal weights when both pay 10 bps slippage;
6. the broader and the shorter look-back variant both ahead of equal weights over the whole period.

#### Scenario: Deeper drawdown

- **WHEN** the largest drawdown is 45% for main and 33% for equal weights
- **THEN** check 4 SHALL be reported as not passed

### Requirement: Decision checks need the default settings

The checks SHALL be shown for every succeeded run. For a run whose period, feed, capital or costs
differ from the defaults, they SHALL carry a note that only a run with default settings counts for
the decision about live portfolios.

#### Scenario: Run with a shorter period

- **WHEN** a user opens a succeeded run that covers only 2023
- **THEN** the checks SHALL be shown with that note

### Requirement: Limits of portfolio results

The results and the report SHALL state that today's stock list is used for the whole period, which
favours stocks that did well and flatters the ranking in particular; that dividends are missing on
all sides and cash earns no interest; and that the period can reject the rule but cannot prove it.

#### Scenario: Reading a result

- **WHEN** a user opens a portfolio result or its report
- **THEN** these limits SHALL be shown

### Requirement: Portfolio report download

A succeeded run SHALL be downloadable as a ZIP with a readable summary of settings, checks and
figures, and CSV files for daily values, monthly rankings with decisions, orders and price coverage.
It SHALL contain no key and no user name. For an unfinished run the system SHALL answer 409.

#### Scenario: Download

- **WHEN** a user downloads the report of a succeeded portfolio backtest
- **THEN** the ZIP SHALL contain every simulated order with day, ticker, side, quantity, price, cost and reason

### Requirement: Weekly and daily schedules

Every portfolio backtest SHALL also simulate the main variant and the variant without indicators with
weekly and with daily decisions: after the last close of each calendar week (Monday to Sunday) and
after every close. The first decision SHALL follow the last close before the period, as for the
monthly schedule. Rules, trading limits, capital and costs SHALL be the same for all schedules. The
user SHALL NOT be able to change the schedules.

#### Scenario: Week with a holiday

- **WHEN** the market is closed on a Friday
- **THEN** the weekly simulation SHALL decide after Thursday's close and trade at the next open

#### Scenario: Trend breaks within a month

- **WHEN** a held stock first fails the long-term trend check at the close of a Tuesday in mid-month
- **THEN** the daily simulation with indicators SHALL sell it at Wednesday's open
- **AND** the monthly one SHALL hold it at least until its next decision

#### Scenario: Nothing to change

- **WHEN** a daily decision keeps all stocks and every deviation is within the drift band
- **THEN** no order SHALL be placed that day

### Requirement: Schedules at higher costs

Both versions SHALL also be simulated at 10 bps slippage with each of the three schedules.

#### Scenario: More trading costs more

- **WHEN** the daily simulation trades more than the monthly one
- **THEN** its return at 10 bps SHALL include the higher slippage on each of its own orders

### Requirement: Schedule comparison

A succeeded run SHALL report monthly, weekly and daily for both versions with total return, yearly
return, largest drawdown, the return of each half, yearly turnover, number of orders, costs paid and
the total return at 10 bps slippage. It SHALL be information: it SHALL NOT change the decision checks,
and no schedule SHALL be marked as the best.

#### Scenario: Weekly has the highest return

- **WHEN** weekly rebalancing returned more than monthly in a run
- **THEN** the comparison SHALL show both returns, SHALL NOT call either schedule better, and the six
  decision checks SHALL still be based on monthly rebalancing

#### Scenario: Run from before this comparison existed

- **WHEN** a user opens or downloads a run that has no weekly and daily simulations
- **THEN** its result and report SHALL be complete as before and SHALL leave out the comparison

### Requirement: Reading the schedule comparison

The comparison SHALL state that several schedules make a lucky result more likely, and that another
schedule is only worth considering if it returned more than the monthly one in both halves of the
period and at 10 bps slippage.

#### Scenario: Reading the comparison

- **WHEN** a user opens the comparison or its section in the report
- **THEN** this note SHALL be shown with it

### Requirement: Schedules in the report

The report SHALL contain the comparison in its readable summary, and the figures, daily values and
orders of the weekly and daily simulations in its CSV files. Each order SHALL carry its reason. The
rankings file SHALL cover the monthly variants only, and the report SHALL say so.

#### Scenario: Looking up a daily sale

- **WHEN** a user looks up a sale of the daily simulation in the downloaded report
- **THEN** the orders file SHALL show its day, ticker, quantity, price, cost and reason

### Requirement: Universe of a portfolio backtest

A user SHALL be able to choose the universe of a portfolio backtest; without a choice it SHALL be the
S&P 500. The run SHALL store and report it. Runs from before this change SHALL report the S&P 500. For a run
on the S&P MidCap 400 universe, the index fund MDY SHALL take the place of SPY in every comparison, check
and chart.

#### Scenario: MidCap run

- **WHEN** a user starts a portfolio backtest with the S&P MidCap 400 universe
- **THEN** the run SHALL use only stocks of that universe and SHALL report it in the list and the detail view

#### Scenario: Comparison of a MidCap run

- **WHEN** a run on the S&P MidCap 400 universe finishes
- **THEN** its result SHALL compare the variants with MDY and with holding the same stocks, and SHALL name both

#### Scenario: Older run

- **WHEN** a user opens a portfolio backtest that ran before there were several universes
- **THEN** it SHALL report the S&P 500 universe
