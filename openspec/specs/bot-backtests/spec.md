# bot-backtests Specification

## Purpose

Replay the strategy-bot presets on historical price bars under the live bots' rules and realistic
costs, compare presets and bar sizes against buy-and-hold on a selection period and an unseen test
period, and export each run for offline analysis.

## Requirements

### Requirement: Backtests switch

The system SHALL offer backtests only while the `BACKTESTS_ENABLED` setting is on. It SHALL be off
by default. While it is off, every backtest endpoint SHALL answer 404 and no backtest SHALL run.

#### Scenario: Off by default

- **WHEN** `BACKTESTS_ENABLED` is not set and a signed-in user calls any backtest endpoint
- **THEN** the system SHALL answer 404

#### Scenario: Enabled deployment

- **WHEN** `BACKTESTS_ENABLED` is `true` and a signed-in user lists backtests
- **THEN** the system SHALL answer with the user's backtest runs

### Requirement: Starting a backtest run

A user SHALL be able to start a run by choosing one or more bot presets, one or more bar sizes (5 minutes,
1 hour, 1 day), a set of eligible stocks of any universe or all eligible stocks of one universe (by
default the S&P 500), a period, a starting capital, the fee and slippage, the share of the period kept for
testing, and the price feed. The run SHALL be queued and processed in the background. The chosen settings
and the sizing rules in force SHALL be stored with the run.

#### Scenario: Run accepted

- **WHEN** a user starts a run with two presets, two bar sizes, ten stocks and one year
- **THEN** the system SHALL answer 202 with a queued run that will produce four combinations

#### Scenario: Whole universe

- **WHEN** a user starts a run for the whole S&P MidCap 400 universe
- **THEN** the run SHALL store the stocks of that universe that were eligible when it was started

#### Scenario: Missing Alpaca keys

- **WHEN** a user without Alpaca keys starts a run
- **THEN** the system SHALL refuse it, name the missing keys and create no run

### Requirement: Run validation

The system SHALL reject a run with an unknown preset, an ineligible or unknown stock, a period that
does not end before today or starts before 2016, a selection or test period shorter than 20 trading
days, or a size above the configured work limit. The answer SHALL be 422 and state the reason; no run SHALL be created.

#### Scenario: Period reaches today

- **WHEN** a user starts a run whose period ends today
- **THEN** the system SHALL answer 422 and create no run

#### Scenario: Run too large

- **WHEN** the presets, bar sizes, stocks and period together exceed the work limit
- **THEN** the system SHALL answer 422 with the limit and the size of the requested run

### Requirement: Run progress and outcome

A run SHALL report its status (queued, running, succeeded, failed or cancelled), its current step
and its progress. Runs SHALL be processed one at a time in the order they were started. A failed run
SHALL state why. A run interrupted by a restart SHALL be marked failed at the next start.

#### Scenario: Progress while running

- **WHEN** a run has finished three of eight combinations
- **THEN** the system SHALL report it as running with three of eight combinations done

#### Scenario: Second run waits

- **WHEN** a user starts a run while another run is being processed
- **THEN** the new run SHALL stay queued until the other one has ended

#### Scenario: Restart during a run

- **WHEN** the backend restarts while a run is queued or running
- **THEN** that run SHALL be reported as failed because of the restart

### Requirement: Cancelling and deleting runs

A user SHALL be able to cancel their own queued or running run and to delete their own finished run.
Deleting SHALL remove its results and trades but keep the stored price bars. A run that has not
ended SHALL NOT be deletable.

#### Scenario: Cancel a running run

- **WHEN** a user cancels a running run
- **THEN** processing SHALL stop and the run SHALL be reported as cancelled

#### Scenario: Delete a run in progress

- **WHEN** a user deletes a run that is still running
- **THEN** the system SHALL answer 409 and keep the run

### Requirement: Run ownership

A user SHALL see and change only their own runs. An administrator SHALL be able to read all runs but
not change another user's.

#### Scenario: Another user's run

- **WHEN** a user who is not an administrator opens another user's run or its report
- **THEN** the system SHALL answer 404

### Requirement: No effect on live trading

A backtest SHALL NOT place, change or cancel any broker order, and SHALL NOT change any bot,
portfolio or their journals. Its processing SHALL run at lower priority than the live jobs and SHALL
limit its price requests so that live bots keep most of the account's call allowance.

#### Scenario: Backtest during market hours

- **WHEN** a run is processed while live bots are active
- **THEN** no broker order SHALL result from it and the bots' scheduled checks SHALL continue

### Requirement: Historical bars

The system SHALL load split-adjusted historical bars for the run's stocks, bar sizes and feed, plus
enough earlier bars for each strategy's look-back. Bars already stored for the same stock, bar size
and feed SHALL be reused and only missing days downloaded.

#### Scenario: Second run over the same period

- **WHEN** a run needs bars that an earlier run has already stored
- **THEN** the system SHALL not download those bars again

#### Scenario: Feeds kept apart

- **WHEN** a period is stored for IEX and a run asks for SIP
- **THEN** the system SHALL download and store the SIP bars separately

### Requirement: Stored bars after a stock split

Before reusing stored bars the system SHALL check that they still match Alpaca's current split
adjustment. When they do not, it SHALL download that stock's bars again and replace the stored ones.

#### Scenario: Split after the first download

- **WHEN** a stock with stored bars has since split 4-for-1 and is used in a new run
- **THEN** the system SHALL replace its stored bars before simulating

### Requirement: Missing price data

A stock without any bars in the period SHALL be left out of the affected bar size, and the run SHALL
name it. A stock whose bars start later than the period SHALL take part from its first bar, and the
run SHALL report that date. A run SHALL fail when no stock has bars.

#### Scenario: One stock has no bars

- **WHEN** one of ten stocks has no bars for the period
- **THEN** the run SHALL finish with nine stocks and name the missing one

#### Scenario: Feed starts later than the period

- **WHEN** a stock's first bar is two months after the start of the period
- **THEN** the run SHALL report that date for the stock

### Requirement: Decisions use completed bars only

The simulation SHALL decide with a bar only after that bar has ended, and SHALL fill the resulting
trade at the open of the stock's next bar in regular trading hours. Decisions SHALL be made only
during regular trading hours. No decision SHALL use a later price.

#### Scenario: Buy signal

- **WHEN** a strategy signals a buy on the bar ending at 10:05
- **THEN** the simulated buy SHALL fill at the open of the stock's next bar, plus slippage

#### Scenario: No next bar

- **WHEN** a signal occurs on the last bar of the period
- **THEN** no trade SHALL be opened

### Requirement: Live bot rules

The simulation SHALL use the live bots' strategies, preset parameters, position sizing and order of
steps: drawdown stop first, then take-profit, stop-loss and strategy exits, then entries in
alphabetical order within the available capital. A stock SHALL be evaluated only when it has a bar
for that moment.

#### Scenario: Not enough capital for every signal

- **WHEN** three stocks signal a buy at the same moment and the capital covers two
- **THEN** the simulation SHALL open the first two in alphabetical order, sized as a live bot would

#### Scenario: Exit frees capital first

- **WHEN** one stock signals an exit and another a buy at the same moment
- **THEN** the exit SHALL be processed before the entry

### Requirement: Take-profit and stop-loss by bar size

On 5-minute bars, take-profit and stop-loss SHALL be checked at each bar's close, as live bots do.
On hourly and daily bars they SHALL be checked against the bar's high and low and fill at the
threshold, or at the bar's open when it opened beyond it. When one bar reaches both thresholds, the
stop-loss SHALL apply.

#### Scenario: Stop-loss inside a daily bar

- **WHEN** a position bought at 100 has a 2% stop-loss and a daily bar opens at 99 with a low of 97
- **THEN** the position SHALL be sold at 98 less slippage

#### Scenario: Gap below the stop-loss

- **WHEN** the same position's next daily bar opens at 95
- **THEN** the position SHALL be sold at 95 less slippage

#### Scenario: Both thresholds in one bar

- **WHEN** a daily bar reaches both the take-profit and the stop-loss
- **THEN** the trade SHALL be recorded as a stop-loss

### Requirement: Drawdown stop in a backtest

When the simulated value has fallen from its peak by the preset's drawdown threshold, the simulation
SHALL sell all positions and make no further trades in that period. The result SHALL state when that
happened, and the value SHALL stay constant afterwards.

#### Scenario: Drawdown stop reached

- **WHEN** a combination with a 5% drawdown stop falls 5% below its peak in March
- **THEN** its result SHALL show the stop date in March and no later trades

### Requirement: Trading costs

Every simulated buy and sell SHALL pay the run's fee and a slippage against the trade, both in basis
points of the trade value. The defaults SHALL be a fee of 0 and a slippage of 3. Each result SHALL
report the total cost.

#### Scenario: Default slippage

- **WHEN** a buy fills at a price of 100 with the default costs
- **THEN** the purchase price SHALL be 100.03

### Requirement: Selection period and test period

Each run SHALL split its period into an earlier selection period and a later test period, by default
70% and 30% of the trading days. Each combination SHALL be simulated separately in both, starting
with the full capital and no positions. Results SHALL be ranked by the selection period only.
Positions still open at the end of a period SHALL be valued at the last close and marked as open.

#### Scenario: Ranking ignores the test period

- **WHEN** combination A leads in the selection period and combination B in the test period
- **THEN** A SHALL be ranked first and both test results SHALL be shown

#### Scenario: Fresh start

- **WHEN** a combination hits its drawdown stop in the selection period
- **THEN** it SHALL still trade in the test period with the full starting capital

### Requirement: Result figures

For each combination and period the system SHALL report return, largest drawdown, number of closed
trades, share of winners, average result per trade in basis points after costs, profit factor,
median holding time, share of time invested, total cost, open positions at the end and any
drawdown-stop date. A figure that cannot be computed SHALL be reported as unavailable, not as zero.

#### Scenario: No trades

- **WHEN** a combination makes no trade in a period
- **THEN** its return SHALL be 0 and its share of winners SHALL be unavailable

### Requirement: Comparison with buy-and-hold

For each bar size and period the system SHALL report the return and largest drawdown of buying the
run's stocks in equal amounts at the start and holding them, with the same costs, and of holding
SPY. Each combination SHALL show its difference to the equal-weight result.

#### Scenario: Bot trails its stocks

- **WHEN** a combination returns 4% and holding the same stocks returns 10%
- **THEN** the result SHALL show a difference of minus 6 percentage points

### Requirement: Trades and value history

For each combination and period the system SHALL store every simulated trade with stock, entry and
exit time and price, quantity, exit reason, cost and result, and one value per trading day. A user
SHALL be able to page through the trades and filter them by stock.

#### Scenario: Trades of one stock

- **WHEN** a user filters a result's trades by one stock
- **THEN** the system SHALL return only that stock's trades, page by page

### Requirement: Limits of the results

Each run and its report SHALL state that today's stock list leaves out companies that have since been
delisted, which makes past results look better than they were. It SHALL also state that repeated use
of the same test period weakens it, how fills are assumed, that IEX covers only part of all trades,
and that live bots currently trade 5-minute bars only.

#### Scenario: Notice on a run

- **WHEN** a user opens a finished run
- **THEN** the system SHALL show these limits with the results

### Requirement: Report download

A user SHALL be able to download a succeeded run as one ZIP file. It SHALL contain a readable
summary with the settings, the comparison and the limits, the settings in machine-readable form, and
CSV files with the figures per combination, all trades, the daily values including buy-and-hold, and
the bar coverage per stock. It SHALL contain no key, account number or user name.

#### Scenario: Download a finished run

- **WHEN** a user downloads the report of a succeeded run
- **THEN** they SHALL receive a ZIP whose trades file lists every simulated trade of the run

#### Scenario: Run not finished

- **WHEN** a user requests the report of a run that has not succeeded
- **THEN** the system SHALL answer 409
