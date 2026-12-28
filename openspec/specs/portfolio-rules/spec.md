# portfolio-rules Specification

## Purpose

Decide without AI which stocks a portfolio should hold: technical indicators decide what may be
bought and what must be sold, the past-year return decides which stocks come first, and the result
is a set of target weights.

## Requirements

### Requirement: Rankable stocks

The rules SHALL use split-adjusted daily closes of the 258 trading days up to the decision day. A
stock SHALL be ranked only if it has at least 220 closes in that window, a close on or at most 5
trading days before each of the two days its score needs, and a close within the last 5 trading
days. Crypto SHALL never be ranked.

#### Scenario: Recently listed stock

- **WHEN** a stock has only 200 trading days of closes
- **THEN** the stock SHALL NOT appear in the ranking and SHALL NOT be bought

#### Scenario: Crypto asset

- **WHEN** the eligible assets include BTC
- **THEN** BTC SHALL NOT be ranked

### Requirement: Ranking score

The score of a stock SHALL be its return from the close 252 trading days before the decision day to
the close 21 trading days before it. Stocks SHALL be ranked by score from high to low, and equal
scores SHALL be ordered by ticker. The rules SHALL use no close after the decision day.

#### Scenario: Latest month is left out

- **WHEN** a stock doubled during the last 21 trading days and was flat before
- **THEN** its score SHALL be 0

#### Scenario: Equal scores

- **WHEN** two stocks have the same score
- **THEN** the ticker that comes first in the alphabet SHALL rank higher

### Requirement: Number of positions

The rules SHALL aim for a number of positions equal to 10% of the ranked stocks, rounded to the
nearest whole number with halves rounded up, and at least 5. The rank limit SHALL be twice that number.

#### Scenario: Usual universe

- **WHEN** 130 stocks are ranked
- **THEN** the rules SHALL aim for 13 positions with a rank limit of 26

#### Scenario: Small universe

- **WHEN** 30 stocks are ranked
- **THEN** the rules SHALL aim for 5 positions with a rank limit of 10

### Requirement: Long-term trend check

A stock SHALL pass the long-term trend check when all three conditions hold on its latest close:
- the close is above its 200-day average (SMA200);
- the 50-day average (SMA50) is above SMA200;
- SMA200 is at least as high as 20 trading days earlier.

The averages SHALL be simple averages of closes, calculated by the same code as the trend gate of AI
portfolios. A missing value SHALL count as not passed.

#### Scenario: Price above a falling average

- **WHEN** a stock closes above SMA200 and SMA50 is above SMA200, but SMA200 is lower than 20 trading days ago
- **THEN** the stock SHALL NOT pass

### Requirement: Buying confirmation

A stock SHALL pass the buying confirmation when all three conditions hold on its latest close:
- the MACD histogram (12, 26, 9) is above 0;
- the 14-day RSI is above 50;
- the close is above the close 120 trading days earlier.

The indicators SHALL be calculated by the same code as the trend gate of AI portfolios. A missing
value SHALL count as not passed.

#### Scenario: Weak RSI

- **WHEN** a stock has a positive MACD histogram and a higher close than 120 trading days ago, but an RSI of 48
- **THEN** the stock SHALL NOT pass

### Requirement: Selling and keeping

A held stock SHALL be kept while it passes the long-term trend check and its rank is within the rank
limit. It SHALL be sold as soon as one of the two fails at a decision. The buying confirmation SHALL
NOT cause a sale. If more stocks qualify to be kept than there are positions, the best-ranked SHALL
be kept.

#### Scenario: Long-term trend breaks

- **WHEN** a held stock is at rank 3 but closes below SMA200 on the decision day
- **THEN** the stock SHALL be sold

#### Scenario: Stock falls behind

- **WHEN** a held stock passes the long-term trend check and is at rank 27 with a rank limit of 26
- **THEN** the stock SHALL be sold

#### Scenario: Short weakness

- **WHEN** a held stock passes the long-term trend check, is at rank 20 of a limit of 26, and has an RSI of 42
- **THEN** the stock SHALL be kept

### Requirement: Buying

Free positions SHALL be filled in ranking order with stocks that are not held, pass the long-term trend
check and the buying confirmation, and rank within the rank limit. The caller SHALL be able to name
stocks that must not be bought; they SHALL keep their rank.

#### Scenario: Best stock has no confirmation

- **WHEN** one position is free, rank 1 fails the buying confirmation and rank 2 passes both checks
- **THEN** rank 2 SHALL be bought and rank 1 SHALL NOT

#### Scenario: Good trend but low rank

- **WHEN** a stock passes both checks and is at rank 40 with a rank limit of 26
- **THEN** it SHALL NOT be bought

### Requirement: Held stock without prices

A held stock that is still eligible but cannot be ranked for lack of prices SHALL be kept and SHALL
count as one of the positions. A held stock that is no longer eligible SHALL be sold.

#### Scenario: Price gap

- **WHEN** a held, eligible stock has had no close for the last 6 trading days
- **THEN** it SHALL be kept and the rules SHALL report it as kept without a rank

### Requirement: Target weights and cash

The rules SHALL give every chosen stock the same weight: one divided by the number of positions they
aim for. Positions that cannot be filled SHALL stay in cash and SHALL NOT raise the weight of the
other stocks.

#### Scenario: Few stocks pass

- **WHEN** the rules aim for 13 positions and only 6 stocks are kept or bought
- **THEN** each SHALL get a weight of one thirteenth and seven thirteenths SHALL stay in cash

#### Scenario: No stock passes

- **WHEN** no stock is held and none passes both checks
- **THEN** the whole portfolio SHALL stay in cash

### Requirement: Explainable and repeatable decisions

The rules SHALL return, next to the weights, the full ranking with each stock's score and the value
and outcome of each of the six conditions, and the reason for each stock bought, kept or sold. The
same prices and holdings SHALL always give the same result.

#### Scenario: Reason for a sale

- **WHEN** a held stock is sold because it closed below SMA200
- **THEN** the result SHALL name that condition with the close and SMA200, and state the stock's rank and the rank limit
