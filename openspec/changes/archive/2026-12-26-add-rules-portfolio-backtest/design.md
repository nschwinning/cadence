# Design

## Context

`add-bot-backtests` added a queue, a worker process, stored split-adjusted bars and a Backtests area
for strategy bots. Its simulator handles one preset per stock with whole-share round trips. A
rules-based portfolio needs something else: all stocks are ranked together, positions are adjusted in
part, and there are only about twelve trading days a year.

Known price history (checked in QA): SIP daily bars from 2016-01-04, IEX from 2020-07-27.

The trend gate of AI portfolios (`technical_indicators/compute.py`) already defines a long-term check
(`regime_pass`) and a short-term check (`momentum_pass`). Today it only filters candidates of AI
portfolios that opted in.

Published evidence on the ranking and its limits:
- Long-short momentum earned about 0.68% a month after costs in US stocks. A stricter rule to buy
  than to keep cut turnover from 34.5% to 18.8% a month and raised the result (Novy-Marx and
  Velikov 2016).
- Cadence only buys. In the largest stocks about 38% of the profit came from the buy side (Israel and
  Moskowitz 2013), so a clearly smaller advantage has to be expected.
- Momentum can trail for years: the US momentum ETF MTUM returned about 77% against 86% for the
  S&P 500 over 2023 to 2025.

## Goals / Non-Goals

**Goals:**
- One exact set of rules, used by the backtest now and by live portfolios later without changes.
- A result that can reject the rules, with checks fixed before the first run.

**Non-Goals:**
- Finding the best parameters. There is no parameter form and no ranking of variants.
- A general portfolio backtest framework. Only these rules are supported.
- Backtesting AI portfolios.

## Decisions

### The rules in order

On each decision day, with N ranked stocks, P = max(5, 10% of N) positions and rank limit K = 2P:

1. Rank all rankable stocks by the return from 252 to 21 trading days ago.
2. Sell every held stock that fails `regime_pass` or ranks below K.
3. If more than P stocks remain, keep the P best-ranked.
4. Fill free positions in ranking order with stocks that pass `regime_pass` and `momentum_pass` and
   rank within K.
5. Every chosen stock gets the weight 1/P. The rest stays in cash.

### Indicators decide, the ranking orders

The indicators give a yes or no per stock, but often more stocks pass than there are positions. The
past-year return decides between them. All rankable stocks are ranked, not only those that pass, so the
limits "10%" and "20%" mean the same number of stocks in good and bad markets.

Buying reaches down to K, not only to P. MACD and RSI often fail even for strong stocks, so a limit of P would
leave much of the money in cash. Buying below K makes no sense, because the stock would be sold at
the next decision.

### MACD and RSI do not sell

They flip often. Selling on them each month would cause many trades and costs. Sales follow only the
slower long-term check and the rank. *Alternative:* sell when the whole gate fails. Rejected for that
reason; it is not added as a variant, because every further variant makes a lucky result more likely.

### Same indicator code and same prices everywhere

The rules call `compute_snapshot` on the split-adjusted Alpaca closes of a fixed window of 258
trading days and use its two gate results. MACD and RSI depend slightly on where the series starts,
so the fixed window makes backtest and live trading agree exactly. The stored nightly indicators are
not used: they exist only for the latest day and use closes that are also adjusted for dividends.
Values on the asset page can therefore differ slightly from those in a run.

The earliest starts leave enough history: about 270 trading days before 2017-02-01 (SIP) and about 255
before 2021-08-02 (IEX), while the rules need 253 for the score and 220 for the averages.

### The rules are a pure module

`cadence/portfolio_rules/rules.py` takes the variant's parameters, closes per stock, trading days,
the decision day, the held stocks, the eligible stocks and the stocks that must not be bought. It returns weights, ranking and reasons. It
does not read the database or the clock. *Alternative:* put it in `cadence/backtests/`. Rejected,
because live code would then import from the backtest package.

### Parameters

252 and 21 trading days are the standard definition of the published factor. The 10%/20% limits come
from the study above. With about 130 stocks this gives 13 positions of about 7.7% each. Equal weights are
used because weighting by score or volatility adds parameters without clear benefit here.

The indicator thresholds are the existing ones of the trend gate. They are not changed for this test. If
the gate constants are changed later, the rules change with them; a test pins the values so that this
cannot happen unnoticed.

### Fixed variants instead of a search

One good result may be luck. If the broader variant or the shorter look-back fails clearly, the main
result depends on exact numbers and should not be trusted. As nothing is selected, a
separate test period is not needed. Halves and calendar years show whether one phase carries it. The variant without indicators answers another
question: do the indicators help? It is shown but is not a check, because portfolios without AI are
meant to follow indicators.
*Alternative:* a parameter grid with a test period. Rejected, because it invites choosing the luckiest entry.

### Decision checks are code

The six checks live in one pure function, which computes them from the stored figures when a result is
read, so they cannot differ from the figures. Writing them down first
prevents adjusting them to the outcome. Equal weights of the same stocks are the main yardstick,
because they share most of the survivorship bias; SPY does not, so beating SPY alone means little.

### Simulation

`cadence/backtests/portfolio_simulator.py` walks through the trading days, values the portfolio at each close,
and on decision days calls the rules and fills at the next open. It uses `Costs` and extends
`ValueTracker` figures from `metrics.py`. The drift band, minimum trade and cash reserve use the
live constants. The live `AIPortfolioExecutor` is not called, because it is tied to a broker and to
order records; a parity test compares the order plan of both on the same inputs instead.

The equal-weight comparison uses the same simulator with every rankable stock as target. It ignores
the drift band and minimum trade, because with 130 positions of about 77 USD each it could otherwise never buy.

A capital below 5,000 USD is refused: the broader variant holds about 26 positions, and small capital
would run into the 100 USD minimum trade.

### Storage and API

- `backtest_runs` gets `kind` (`bots` or `portfolio`, default `bots`). Queue, status, cancel, delete
  and ownership then work unchanged. The worker chooses the job by `kind`.
- New table `portfolio_backtest_results`: run, series (`main`, `broader`, `shorter_lookback`,
  `without_indicators`, `equal_weight`, `spy`, `main_10bps`, `equal_weight_10bps`), figures, daily values, rankings and
  orders as JSON, unique per run and series. At roughly a thousand orders per series, single order rows are
  not worth a table. *Alternative:* reuse `backtest_results` and `backtest_trades`. Rejected: they
  need a preset, a segment and whole-share round trips.
- `POST /backtests/portfolio` starts a run and `GET /backtests/portfolio/{id}` returns it. The list, cancel,
  delete and report endpoints are shared. List entries carry `kind`, and the fields that only bot
  runs have move into a type-specific part (discriminated union in the frontend).
- A portfolio run opened through the bot-run endpoint answers 404, and the other way round.

### A page instead of a command

A command-line script would be less work, but the user starts backtests from the Backtests page on
the QA system and works with the downloaded ZIP. The page stays small: checks, two tables, one chart.
Orders and rankings are only in the ZIP.

## Risks / Trade-offs

- [Indicators sell late after a fall and buy back late after a recovery] → the variant without
  indicators shows the price of this.
- [Cash lowers the return in rising markets, so the checks against fully invested comparisons are hard
  to pass] → the checks stay as they are; the average cash share and the drawdown are reported.
- [Survivorship bias flatters the ranking: today's list contains the winners] → stated with every
  result; equal weights of the same stocks as main yardstick. A failed result is therefore strong
  evidence, a passed one is weak, so step 2 still starts with paper trading.
- [About nine years contain few independent periods] → halves and calendar years are reported; no
  claim of proof.
- [Dividends are missing] → missing on all sides; momentum stocks tend to pay less, so the
  comparisons are understated slightly more than the rules.
- [The backtest differs from later live trading] → shared rules, shared constants, parity test.
- [Changing the list response could break the bot backtest pages] → existing tests stay, plus a
  mixed-list test.

## Migration Plan

1. Sync and archive `add-bot-backtests` first, so the shared rules are in the main specs.
2. Deploy to QA. The migration only adds a column with a default and a table.
3. The user starts one run with default settings. Its checks decide about `add-rules-based-portfolios`.

Rollback: deploy the previous release and downgrade the migration; only portfolio backtest results are lost.
