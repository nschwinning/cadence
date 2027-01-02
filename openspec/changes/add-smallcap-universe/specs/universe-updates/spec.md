## ADDED Requirements

### Requirement: Providers of the index lists

The two lists of the S&P 500 and of the S&P MidCap 400 SHALL come from two independent providers. For the
S&P SmallCap 600 they SHALL be the holdings of a fund that follows the whole index, and the combined holdings
of two funds that follow its growth and its value half. Entries of a holdings file that are not stocks, such
as cash, futures and leftover rights, SHALL be ignored.

#### Scenario: One of the two half funds is missing

- **WHEN** the holdings of the value fund of the S&P SmallCap 600 cannot be loaded or are 20 days old
- **THEN** the update SHALL fail, SHALL name that fund in its reason, and SHALL change nothing

#### Scenario: Stock in both halves

- **WHEN** the growth fund and the value fund both hold a stock
- **THEN** it SHALL count as one stock of the index

#### Scenario: Entries that are not stocks

- **WHEN** a holdings file contains 603 stocks, one future and two leftover rights
- **THEN** the list SHALL have 603 stocks, and none of the other entries SHALL count as a difference

### Requirement: Sectors of the S&P SmallCap 600

The sector of an S&P SmallCap 600 stock SHALL be the official one from a public list of the index. For a
stock missing in that list, the system SHALL use the sector of the market data provider, translated to the
sectors of the index. The public list SHALL NOT decide whether a stock belongs to the index.

#### Scenario: Stock missing in the public list

- **WHEN** a stock of the index is missing in the public list and the market data provider assigns it to
  "Technology"
- **THEN** it SHALL count as an Information Technology stock and MAY be added

#### Scenario: Public list names a former member

- **WHEN** the public list contains a stock that none of the fund holdings contain
- **THEN** the stock SHALL count as outside the index

#### Scenario: Both sources know the sector

- **WHEN** the public list and the market data provider assign a stock to different sectors
- **THEN** the sector of the public list SHALL be used

### Requirement: Missing sectors of the S&P SmallCap 600

A stock whose sector neither source knows SHALL stay in the universe if it is already there, SHALL NOT be
added and SHALL NOT count towards a share. An update and a preview SHALL fail without a change when the
public list cannot be read, when it lacks more than 100 stocks of the index, or when more than 10 stocks have
no known sector.

#### Scenario: Unknown sector

- **WHEN** neither source knows the sector of one stock of the index
- **THEN** the update SHALL NOT add it, and SHALL keep it if it is already in the universe

#### Scenario: Market data provider does not answer

- **WHEN** 26 stocks are missing in the public list and the market data provider answers for none of them
- **THEN** the update SHALL fail with a readable reason and change nothing

## MODIFIED Requirements

### Requirement: Target number of universe stocks

An administrator SHALL be able to set a target number of stocks for each stock universe and to turn it off: a
whole number from 55 to 400 for the S&P 500 and from 55 to 300 for the S&P MidCap 400 and for the
S&P SmallCap 600. While a universe has no target, the system SHALL NOT update it by itself. Every signed-in
user SHALL be able to read the targets. The Crypto universe SHALL have no target and SHALL never be changed
by an update.

#### Scenario: No target

- **WHEN** no target was ever set and the scheduled job runs
- **THEN** the universe SHALL stay unchanged and no index list SHALL be loaded

#### Scenario: Outside the range

- **WHEN** an administrator submits 50 or 500 for the S&P 500, or 350 for the S&P MidCap 400 or the
  S&P SmallCap 600
- **THEN** the system SHALL answer 422 and keep the previous target

#### Scenario: Not an administrator

- **WHEN** a user without the admin role submits a target
- **THEN** the system SHALL answer 403 and keep the previous target

#### Scenario: Crypto

- **WHEN** the S&P 500 universe has 131 stocks, the Crypto universe has 4 assets and the target is 130
- **THEN** the update SHALL count 131 and SHALL leave the Crypto universe alone

#### Scenario: Only one universe has a target

- **WHEN** the S&P 500 has the target 130 and the other stock universes have none
- **THEN** only the S&P 500 universe SHALL be updated

### Requirement: Baseline index

Each stock universe SHALL have one baseline index: the S&P 500, the S&P MidCap 400 or the S&P SmallCap 600.
The Crypto universe SHALL have none. Every signed-in user SHALL be able to read which index a universe uses.
The system SHALL NOT offer a way to change it. In this specification, "the universe" is the universe being
updated and "the index" is its baseline index.

#### Scenario: Read the index

- **WHEN** a signed-in user reads the state of the monthly update of the S&P 500 universe, with or without a
  target
- **THEN** the answer SHALL name the S&P 500 as the baseline index

#### Scenario: Second universe

- **WHEN** a signed-in user reads the state of the monthly update of the S&P MidCap 400 universe
- **THEN** the answer SHALL name the S&P MidCap 400 as the baseline index

#### Scenario: Third universe

- **WHEN** a signed-in user reads the state of the monthly update of the S&P SmallCap 600 universe
- **THEN** the answer SHALL name the S&P SmallCap 600 as the baseline index

### Requirement: Checked index lists

Each update SHALL load the current members of the index as two separately published lists. It SHALL fail
without a change when one cannot be loaded, has an unexpected number of stocks (S&P 500: outside 480 to 520,
S&P MidCap 400: outside 380 to 420, S&P SmallCap 600: outside 580 to 620), is older than 14 days by its own
date, or differs from the other in more than 10 stocks. A stock SHALL count as outside the index only when
both lists lack it, and SHALL be added only when both contain it.

#### Scenario: One list is incomplete

- **WHEN** one source returns only 300 stocks
- **THEN** the update SHALL fail and no stock SHALL be added, removed or moved

#### Scenario: One list is a few days behind

- **WHEN** a universe stock is missing in one list and still in the other
- **THEN** the stock SHALL stay in the universe

#### Scenario: Different spelling of a symbol

- **WHEN** one list says `BRK.B` and the universe has `BRK-B`
- **THEN** both SHALL be treated as the same stock

#### Scenario: List of the wrong index

- **WHEN** a source for the S&P MidCap 400 returns 503 stocks
- **THEN** the update SHALL fail and change nothing

### Requirement: Sector shares

The target SHALL be split among the 11 sectors of the index in proportion to their number of stocks in the
index, with at least 5 stocks per sector and never more than the sector has companies in the index, so
that the shares add up to the target. The sector SHALL be the one the index uses, as far as it is known.
Pinned stocks outside the index SHALL NOT count towards a share and SHALL come on top of the target.

#### Scenario: Target 130

- **WHEN** the S&P 500 has 83 industrial, 77 financial, 76 technology, 60 health care, 48 consumer discretionary, 33 consumer staples, 30 utility, 29 real estate, 23 materials, 22 communication and 22 energy stocks
- **THEN** the shares SHALL be 21, 20, 20, 15, 12, 9, 8, 7, 6, 6 and 6

#### Scenario: Smallest target

- **WHEN** the target is 55
- **THEN** every sector SHALL get 5 stocks

#### Scenario: Pinned stock outside the index

- **WHEN** the target is 130 and only ASML is pinned and outside the index
- **THEN** the balanced universe SHALL have 131 stocks

#### Scenario: Small sector of the S&P MidCap 400

- **WHEN** the index has 5 communication stocks and the target is 130
- **THEN** the share of that sector SHALL be 5

#### Scenario: Not enough eligible companies

- **WHEN** a sector has a share of 5 and only 4 of its companies are eligible
- **THEN** the sector SHALL stay at 4 stocks and no other sector SHALL get more than its share

### Requirement: One update per job run

One job run SHALL carry out at most one universe update. When several universes are due, they SHALL follow
one job run after the other in the order S&P 500, S&P MidCap 400, S&P SmallCap 600. A failed update of one
universe SHALL NOT keep the others from being updated on the same day.

#### Scenario: Both universes are due

- **WHEN** the S&P 500 and the S&P MidCap 400 universe have a target and the first job run of the month starts
- **THEN** it SHALL update the S&P 500 universe, and the next job run SHALL update the S&P MidCap 400 universe

#### Scenario: One universe fails

- **WHEN** the update of the S&P 500 universe failed today
- **THEN** the next job run of the same day SHALL update the S&P MidCap 400 universe

#### Scenario: Three universes are due

- **WHEN** all three stock universes have a target and the first job run of the month starts
- **THEN** three job runs in a row SHALL update the S&P 500, the S&P MidCap 400 and the S&P SmallCap 600 universe

### Requirement: Moved stocks in portfolios of another universe

A portfolio with another universe than the S&P 500 that includes the watchlist SHALL sell a watchlist
stock that moved to the S&P 500 universe, under the same rules as for a stock removed from the watchlist.
Until it is sold, the watchlist SHALL show the stock as being removed. An update of any other universe
SHALL NOT move watchlist stocks.

#### Scenario: S&P 500 portfolio holds the stock

- **WHEN** a watchlist stock moves to the S&P 500 universe and an S&P 500 portfolio with the watchlist holds it
- **THEN** the portfolio SHALL keep it

#### Scenario: MidCap portfolio holds the stock

- **WHEN** a watchlist stock moves to the S&P 500 universe and an S&P MidCap 400 portfolio with the watchlist holds it
- **THEN** that portfolio SHALL sell it and SHALL name the watchlist removal as the cause

#### Scenario: MidCap update

- **WHEN** the S&P MidCap 400 universe is updated and a member of its index is on the watchlist
- **THEN** the stock SHALL stay on the watchlist

#### Scenario: SmallCap update

- **WHEN** the S&P SmallCap 600 universe is updated and a member of its index is on the watchlist
- **THEN** the stock SHALL stay on the watchlist
