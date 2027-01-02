## ADDED Requirements

### Requirement: Crypto universe

Every crypto asset SHALL belong to the Crypto universe and to no other list. A stock SHALL NOT join it. The
Crypto universe SHALL have no index, no target, no pins and no monthly update; it SHALL change only when an
asset is added, recommended, discovered by an AI portfolio or removed. Crypto assets stored before this
change SHALL be in it.

#### Scenario: Existing crypto

- **WHEN** Bitcoin was stored before this change
- **THEN** it SHALL be in the Crypto universe and in no stock universe, with its prices and trades unchanged

#### Scenario: Target for crypto

- **WHEN** an administrator submits a target or asks for a preview for the Crypto universe
- **THEN** the system SHALL answer 422 and change nothing

#### Scenario: Monthly update

- **WHEN** both stock universes are updated
- **THEN** no asset SHALL join or leave the Crypto universe

### Requirement: Crypto of a portfolio

An AI portfolio whose asset scope includes crypto SHALL use the Crypto universe in addition to its stock
universe and, if included, the watchlist. This SHALL also apply to portfolios built before this change. The
Crypto universe SHALL NOT be selectable as the universe of a portfolio, bot or backtest. Rules-based
portfolios, bots, orchestrators and backtests SHALL NOT use it.

#### Scenario: Stocks and crypto

- **WHEN** an AI portfolio with the S&P MidCap 400 universe and an asset scope of stocks and crypto is rebalanced
- **THEN** its candidates SHALL be the stocks of that universe and the assets of the Crypto universe

#### Scenario: Stocks only

- **WHEN** an AI portfolio with an asset scope of stocks only is rebalanced
- **THEN** no crypto asset SHALL be among its candidates

#### Scenario: Existing mixed portfolio

- **WHEN** a portfolio that was built before this change and holds stocks and crypto is rebalanced
- **THEN** it SHALL have the same candidates as before and SHALL NOT sell anything because of this change

#### Scenario: Crypto named as the universe

- **WHEN** a client builds a portfolio, bot or backtest with the Crypto universe as its universe
- **THEN** the system SHALL answer 422 and create nothing

## MODIFIED Requirements

### Requirement: Available universes

The system SHALL offer exactly three universes: "S&P 500", which follows the S&P 500, "S&P MidCap 400",
which follows the S&P MidCap 400, and "Crypto", which follows no index. Every signed-in user SHALL be able
to read them with their name, number of assets and number of eligible assets, and the two stock universes
also with their index, allowed target range, target and last update. The system SHALL NOT offer a way to
add, rename or remove a universe.

#### Scenario: Read the universes

- **WHEN** a signed-in user reads the universes
- **THEN** the answer SHALL contain the S&P 500, the S&P MidCap 400 and Crypto in this order, the first two
  with their index and number of stocks, and Crypto with its number of assets and without an index or target

#### Scenario: Unknown universe

- **WHEN** a request names a universe that does not exist
- **THEN** the system SHALL answer 422 and change nothing

### Requirement: Lists of a stock

A stock SHALL belong to at least one list: the S&P 500 universe, the S&P MidCap 400 universe or the
watchlist. It MAY belong to several, but not to the S&P 500 universe and the watchlist, except while its
removal from one of them is not finished. Its price data, criteria and fundamentals SHALL exist once,
whatever its number of lists. Pins and removals SHALL apply to one list only. These three lists SHALL
contain only stocks.

#### Scenario: Two lists

- **WHEN** a stock is in the S&P MidCap 400 universe and on the watchlist
- **THEN** both lists SHALL contain it, and its stored prices SHALL be the same in both

#### Scenario: Pin in one universe

- **WHEN** an administrator pins a stock in the S&P MidCap 400 universe that is also on the watchlist
- **THEN** a watchlist update SHALL still be able to remove it from the watchlist

#### Scenario: Stock universe without crypto

- **WHEN** a user reads the assets of the S&P 500 universe while the Crypto universe has 4 assets
- **THEN** the answer SHALL contain none of them, and they SHALL NOT be part of its number of assets

### Requirement: Building on an empty universe

The system SHALL refuse with 422 to build a portfolio that may hold stocks on a universe without an
eligible stock, name the reason, and create nothing. It SHALL do the same for a crypto-only portfolio while
the Crypto universe is empty.

#### Scenario: No stocks yet

- **WHEN** a user builds a rules-based portfolio with the S&P MidCap 400 universe before its first update
- **THEN** the system SHALL answer 422 and say that this universe has no eligible stocks yet

#### Scenario: Crypto only

- **WHEN** a user builds an AI portfolio that holds crypto only while the Crypto universe has an asset
- **THEN** the system SHALL accept the request, whatever the number of stocks in the universes

#### Scenario: No crypto yet

- **WHEN** a user builds an AI portfolio that holds crypto only while the Crypto universe is empty
- **THEN** the system SHALL answer 422 and say that there are no crypto assets yet

#### Scenario: Stocks and crypto without crypto assets

- **WHEN** a user builds an AI portfolio for stocks and crypto while its stock universe has eligible stocks and the Crypto universe is empty
- **THEN** the system SHALL accept the request

## REMOVED Requirements

### Requirement: Crypto belongs to every universe

**Reason**: Crypto has its own universe. Showing and counting it in each stock universe mixed it into the
figures of indexes it is not part of.

**Migration**: Existing crypto assets move to the Crypto universe. "Crypto of a portfolio" keeps them
available to AI portfolios whose scope includes crypto.
