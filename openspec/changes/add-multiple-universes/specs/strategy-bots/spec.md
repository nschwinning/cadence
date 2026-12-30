## ADDED Requirements

### Requirement: Universe stocks of a bot

A bot MAY trade eligible stocks of any universe, also of several at once. A client that chooses all stocks
of a universe SHALL name it; without a name it SHALL be the S&P 500. In this specification, "the whole
universe" is the named universe. A stock that is only on the watchlist SHALL NOT be available.

#### Scenario: Stocks of both universes

- **WHEN** a client creates a bot with one stock of each universe
- **THEN** the system SHALL accept the request

#### Scenario: All stocks of one universe

- **WHEN** a client creates a bot for all stocks of the S&P MidCap 400 universe
- **THEN** the bot SHALL trade the stocks of that universe that are eligible at its creation

#### Scenario: No eligible stock

- **WHEN** a client creates a bot for all stocks of a universe without an eligible stock
- **THEN** the system SHALL refuse the request and create no bot

## MODIFIED Requirements

### Requirement: Bots are independent of later universe changes

A bot SHALL keep trading the stocks chosen at its creation, also after one of them was removed from a
universe. The removal SHALL NOT sell the bot's position, stop the bot or change its history. Stocks added
to a universe later SHALL NOT join an existing bot.

#### Scenario: Stock of a running bot is removed

- **WHEN** a bot holds a stock that a universe update removes and deletes
- **THEN** the bot SHALL keep the position and SHALL exit it by its own rules

#### Scenario: Bot without a position in the stock

- **WHEN** a bot's strategy signals an entry in one of its stocks after that stock was deleted
- **THEN** the bot SHALL be able to buy it

#### Scenario: Stock is added again

- **WHEN** a deleted stock is added to the universe again
- **THEN** the bot SHALL still have at most one position in it
