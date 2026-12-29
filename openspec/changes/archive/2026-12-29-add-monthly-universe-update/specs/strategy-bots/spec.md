# Spec Delta

## ADDED Requirements

### Requirement: Bots are independent of later universe changes

A bot SHALL keep trading the stocks chosen at its creation, also after one of them was removed from the
universe. The removal SHALL NOT sell the bot's position, stop the bot or change its history. Stocks added
to the universe later SHALL NOT join an existing bot.

#### Scenario: Stock of a running bot is removed

- **WHEN** a bot holds a stock that a universe update removes and deletes
- **THEN** the bot SHALL keep the position and SHALL exit it by its own rules

#### Scenario: Bot without a position in the stock

- **WHEN** a bot's strategy signals an entry in one of its stocks after that stock was deleted
- **THEN** the bot SHALL be able to buy it

#### Scenario: Stock is added again

- **WHEN** a deleted stock is added to the universe again
- **THEN** the bot SHALL still have at most one position in it
