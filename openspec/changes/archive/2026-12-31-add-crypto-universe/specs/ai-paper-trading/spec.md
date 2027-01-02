## MODIFIED Requirements

### Requirement: Universe of an AI portfolio

A user SHALL be able to choose the stock universe when building an AI portfolio; without a choice it SHALL
be the S&P 500. It SHALL be frozen for the life of the portfolio. The opening allocation and every
rebalance SHALL offer the AI only assets of the portfolio's own lists, within its asset scope: the stock
universe, the watchlist if included, and the Crypto universe. The prompt SHALL name the stock universe and
its index when the scope includes stocks.

#### Scenario: MidCap portfolio

- **WHEN** an AI portfolio with the S&P MidCap 400 universe, stocks and crypto in its scope and without the watchlist is rebalanced
- **THEN** the candidates SHALL be the stocks of that universe and the assets of the Crypto universe, and no stock that is only in another list

#### Scenario: Universe not given

- **WHEN** a client builds an AI portfolio without naming a universe
- **THEN** the portfolio SHALL have the S&P 500 universe

#### Scenario: Scope changed later

- **WHEN** the scope of a stocks-only portfolio is changed to stocks and crypto
- **THEN** its next rebalance SHALL also offer the assets of the Crypto universe

### Requirement: New stocks join the portfolio's universe

A new stock an AI portfolio discovers SHALL join the stock universe of that portfolio, and new crypto SHALL
join the Crypto universe. A stock that is already
stored because of another list SHALL join it without a second record. A stock that this universe cannot
take, because it is on the watchlist and the universe is the S&P 500, SHALL NOT be added or bought.

#### Scenario: Discovery by a MidCap portfolio

- **WHEN** an AI portfolio with the S&P MidCap 400 universe proposes a new tradable stock and that universe has no target
- **THEN** the stock SHALL join the S&P MidCap 400 universe only

#### Scenario: Discovery of crypto

- **WHEN** an AI portfolio with the S&P MidCap 400 universe and crypto in its scope proposes a new tradable coin
- **THEN** the coin SHALL join the Crypto universe only
