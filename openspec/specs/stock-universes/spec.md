# stock-universes Specification

## Purpose

Offer several stock universes, each following one index, let a user choose one for each portfolio, and
define what happens to a stock that belongs to more than one list.

## Requirements

### Requirement: Available universes

The system SHALL offer exactly two universes: "S&P 500", which follows the S&P 500, and "S&P MidCap 400",
which follows the S&P MidCap 400. Every signed-in user SHALL be able to read them with their name, index,
allowed target range, target, current number of stocks, number of eligible stocks and last update. The
system SHALL NOT offer a way to add, rename or remove a universe.

#### Scenario: Read the universes

- **WHEN** a signed-in user reads the universes
- **THEN** the answer SHALL contain both, the S&P 500 first, each with its index and its number of stocks

#### Scenario: Unknown universe

- **WHEN** a request names a universe that does not exist
- **THEN** the system SHALL answer 422 and change nothing

### Requirement: Lists of a stock

A stock SHALL belong to at least one list: the S&P 500 universe, the S&P MidCap 400 universe or the
watchlist. It MAY belong to several, but not to the S&P 500 universe and the watchlist, except while its
removal from one of them is not finished. Its price data, criteria and fundamentals SHALL exist once,
whatever its number of lists. Pins and removals SHALL apply to one list only.

#### Scenario: Two lists

- **WHEN** a stock is in the S&P MidCap 400 universe and on the watchlist
- **THEN** both lists SHALL contain it, and its stored prices SHALL be the same in both

#### Scenario: Pin in one universe

- **WHEN** an administrator pins a stock in the S&P MidCap 400 universe that is also on the watchlist
- **THEN** a watchlist update SHALL still be able to remove it from the watchlist

### Requirement: Crypto belongs to every universe

A crypto asset SHALL belong to no list. It SHALL be shown with every universe and SHALL be available to AI
portfolios of every universe within their asset scope. It SHALL NOT count towards the target of a universe.

#### Scenario: Crypto in a MidCap portfolio

- **WHEN** an AI portfolio with the S&P MidCap 400 universe and an asset scope that includes crypto is rebalanced
- **THEN** the crypto assets SHALL be among its candidates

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
eligible stock, name the reason, and create nothing.

#### Scenario: No stocks yet

- **WHEN** a user builds a rules-based portfolio with the S&P MidCap 400 universe before its first update
- **THEN** the system SHALL answer 422 and say that this universe has no eligible stocks yet

#### Scenario: Crypto only

- **WHEN** a user builds an AI portfolio that holds crypto only
- **THEN** the system SHALL accept the request, whatever the number of stocks in the universes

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
