# Spec Delta

## MODIFIED Requirements

### Requirement: Watchlist stocks in rules-based portfolios

A user SHALL be able to include watchlist stocks when building a rules-based portfolio. The option SHALL
be off by default and SHALL NOT change after the build. While it is on, the rules SHALL also rank the
watchlist stocks that pass the price, daily turnover and market cap criteria, whatever their history
criterion says. The same SHALL apply to universe stocks that fail only the history criterion. Portfolios
built before this option SHALL have it off.

#### Scenario: Option not given

- **WHEN** a client asks for a rules-based portfolio without naming the option
- **THEN** the portfolio SHALL be decided on eligible universe stocks only

#### Scenario: Young company

- **WHEN** a portfolio with the option is rebalanced and a watchlist stock with 2 years of prices fails only the history criterion
- **THEN** that stock SHALL be ranked and SHALL be bought if its rank and the rule version allow it

#### Scenario: Too small

- **WHEN** a watchlist stock failed the market cap criterion
- **THEN** it SHALL NOT be ranked or bought

#### Scenario: Universe stock without enough history

- **WHEN** a universe stock fails the history criterion
- **THEN** it SHALL be ranked in a portfolio with the option, and SHALL NOT be ranked in any other

#### Scenario: Young stock moves to the universe

- **WHEN** a portfolio with the option holds a watchlist stock with 3 years of prices and the stock moves to the universe
- **THEN** the next rebalance SHALL rank it as before and SHALL NOT sell it as no longer eligible

#### Scenario: Removed from the watchlist

- **WHEN** a portfolio with the option holds a watchlist stock that is no longer on the watchlist or in the universe
- **THEN** the next rebalance SHALL sell it as no longer eligible

#### Scenario: Backtest

- **WHEN** a user starts a portfolio backtest
- **THEN** it SHALL use eligible universe stocks only
