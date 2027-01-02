## MODIFIED Requirements

### Requirement: Available universes

The system SHALL offer exactly four universes: "S&P 500", "S&P MidCap 400" and "S&P SmallCap 600", which
follow the index of the same name, and "Crypto", which follows none. Every signed-in user SHALL be able to
read them with their name, number of assets and number of eligible assets, and the stock universes also with
their index, target range, target and last update. No universe can be added, renamed or removed.

#### Scenario: Read the universes

- **WHEN** a signed-in user reads the universes
- **THEN** the answer SHALL contain the S&P 500, the S&P MidCap 400, the S&P SmallCap 600 and Crypto in this
  order, the first three with their index and number of stocks, and Crypto with its number of assets and without an index or target

#### Scenario: Unknown universe

- **WHEN** a request names a universe that does not exist
- **THEN** the system SHALL answer 422 and change nothing

#### Scenario: New universe without a target

- **WHEN** no target was ever set for the S&P SmallCap 600
- **THEN** its universe SHALL be listed with 0 stocks and without a target

### Requirement: Lists of a stock

A stock SHALL belong to at least one list: the S&P 500 universe, the S&P MidCap 400 universe, the
S&P SmallCap 600 universe or the watchlist. It MAY belong to several, but not to the S&P 500 universe and the
watchlist, except while its removal from one of them is not finished. Its price data, criteria and
fundamentals SHALL exist once, whatever its number of lists. Pins and removals SHALL apply to one list only.
These four lists SHALL contain only stocks.

#### Scenario: Two lists

- **WHEN** a stock is in the S&P MidCap 400 universe and on the watchlist
- **THEN** both lists SHALL contain it, and its stored prices SHALL be the same in both

#### Scenario: Pin in one universe

- **WHEN** an administrator pins a stock in the S&P MidCap 400 universe that is also on the watchlist
- **THEN** a watchlist update SHALL still be able to remove it from the watchlist

#### Scenario: Stock universe without crypto

- **WHEN** a user reads the assets of the S&P 500 universe while the Crypto universe has 4 assets
- **THEN** the answer SHALL contain none of them, and they SHALL NOT be part of its number of assets

#### Scenario: Stock changes to a larger index

- **WHEN** a stock left the S&P SmallCap 600 for the S&P MidCap 400 and only the S&P MidCap 400 universe was updated since
- **THEN** it MAY be in both universes until the S&P SmallCap 600 universe is updated
