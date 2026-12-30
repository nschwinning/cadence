## ADDED Requirements

### Requirement: Candidates of a rebalance follow the session's universe

Where this specification speaks of the asset universe of a session, it SHALL mean the assets of the
session's own universe and, if the session includes it, the watchlist. A held stock that is in none of
these lists SHALL be handled like a held stock that is no longer an asset.

#### Scenario: Two portfolios with different universes

- **WHEN** one S&P 500 portfolio and one S&P MidCap 400 portfolio are rebalanced on the same day
- **THEN** each SHALL be decided on the assets of its own universe only

#### Scenario: Prices for stop-losses

- **WHEN** a portfolio holds a stock of the S&P MidCap 400 universe and has a stop-loss
- **THEN** the stop-loss SHALL be checked as for a stock of the S&P 500 universe
