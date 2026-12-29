# Spec Delta

## ADDED Requirements

### Requirement: Index stocks do not join the watchlist

While a target number of universe stocks is set, a watchlist update SHALL NOT add a stock that was in the
baseline index at the last successful universe update. It SHALL also not add a stock that a universe update removed
in the last 90 days.

#### Scenario: Stock of the index

- **WHEN** the AI proposes a stock for the watchlist that is in the index
- **THEN** the watchlist update SHALL NOT add it

#### Scenario: Recently removed from the universe

- **WHEN** the AI proposes a stock that is outside the index and was removed from the universe last month
- **THEN** the watchlist update SHALL NOT add it
