# stock-universes Specification

## Purpose

Offer several stock universes, each following one index, let a user choose one for each portfolio, and
define what happens to a stock that belongs to more than one list.

## Requirements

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

### Requirement: Reference index of the watchlist

There SHALL be one watchlist for all universes, and its reference index SHALL be the S&P 500. Its target
size SHALL be a percentage of the S&P 500 universe, and only a stock that joins the S&P 500 SHALL leave it
for a universe. The S&P MidCap 400 universe SHALL NOT change the watchlist.

#### Scenario: MidCap universe grows

- **WHEN** a monthly update adds 100 stocks to the S&P MidCap 400 universe
- **THEN** the target size of the watchlist SHALL stay the same

#### Scenario: Watchlist stock is in the MidCap index

- **WHEN** a watchlist stock is a member of the S&P MidCap 400
- **THEN** it SHALL stay on the watchlist, whether the S&P MidCap 400 universe contains it or not

### Requirement: Universe of a portfolio

A user SHALL be able to choose one universe when building an AI or rules-based portfolio. Without a choice
it SHALL be the S&P 500. The universe SHALL NOT change after the build, and reads of the portfolio SHALL
report it. The watchlist option SHALL be available with every universe. Portfolios built before this
change SHALL have the S&P 500 universe.

#### Scenario: Universe chosen

- **WHEN** a user builds a portfolio with the S&P MidCap 400 universe
- **THEN** the portfolio SHALL report that universe for its whole life

#### Scenario: Existing portfolio

- **WHEN** a user opens a portfolio built before this change
- **THEN** it SHALL report the S&P 500 universe and SHALL trade as before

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

### Requirement: Stocks a portfolio can buy

A portfolio SHALL buy only stocks of its own lists: its universe and, if it includes the watchlist, the
watchlist. A stock in both SHALL be one candidate. A stock being removed from one of these lists SHALL
still be a candidate when the other list keeps it.

#### Scenario: Stock of the other universe

- **WHEN** a portfolio with the S&P MidCap 400 universe is rebalanced
- **THEN** no stock that is only in the S&P 500 universe SHALL be among its candidates

#### Scenario: Stock in both lists

- **WHEN** a portfolio includes the watchlist and a stock is in its universe and on the watchlist
- **THEN** the stock SHALL be ranked and bought once

#### Scenario: Removed from one of two lists

- **WHEN** a stock is being removed from the S&P MidCap 400 universe and stays on the watchlist
- **THEN** a portfolio with that universe and the watchlist SHALL still be able to buy it

### Requirement: Which portfolios sell a removed stock

When a stock is removed from a list, an active portfolio that holds it SHALL sell it only when none of the
portfolio's own lists keeps the stock. This SHALL apply to every update of a universe and of the watchlist.

#### Scenario: Portfolio of another universe

- **WHEN** a stock on the watchlist is removed from the S&P MidCap 400 universe and an S&P 500 portfolio with the watchlist holds it
- **THEN** that portfolio SHALL keep it

#### Scenario: Watchlist keeps the stock

- **WHEN** the same stock is held by one S&P MidCap 400 portfolio with the watchlist and one without
- **THEN** only the portfolio without the watchlist SHALL sell it

### Requirement: End of a removal

A stock being removed from a list SHALL leave it once no active portfolio still has to sell it, no such
portfolio has an unfinished order for it and no rebalance is running that could still buy it. The stock
SHALL be deleted only when it then belongs to no list. Past trades SHALL stay unchanged.

#### Scenario: Another list keeps it

- **WHEN** a stock leaves the S&P MidCap 400 universe and is on the watchlist
- **THEN** it SHALL no longer be in that universe and SHALL stay on the watchlist with its prices and fundamentals

#### Scenario: Last list

- **WHEN** a stock leaves its only list and no portfolio holds it any more
- **THEN** the stock SHALL be deleted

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
