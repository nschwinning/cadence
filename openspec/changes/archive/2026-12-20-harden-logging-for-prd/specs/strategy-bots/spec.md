## ADDED Requirements

### Requirement: Broker rejection of a bot entry

When the broker rejects a strategy bot's entry order, the tick SHALL treat that symbol as not
entered. The bot's other symbols, its open positions and its value point for the tick SHALL be
processed as usual. The tick's decision log SHALL record the symbol with the outcome `rejected` and
the broker's message as the reason. The bot detail page SHALL label the outcome "Rejected". A
rejected entry SHALL NOT count as a failed bot. A refusal because this deployment may not trade
its account (trading disabled) is not a broker rejection: it SHALL fail the bot as before.

#### Scenario: Insufficient buying power

- **WHEN** a bot tries to enter AAPL and MSFT, and the broker rejects the AAPL order for
  insufficient buying power
- **THEN** the MSFT entry SHALL proceed, AAPL SHALL be recorded as `rejected` with the broker's
  message, and the tick SHALL NOT report the bot as failed

#### Scenario: Repeated rejection

- **WHEN** the same rejection repeats on every tick
- **THEN** each tick SHALL record `rejected` for that symbol and the bot SHALL keep running

#### Scenario: Trading disabled

- **WHEN** a bot tries to enter AAPL while this deployment's trading is disabled (for example a
  paper configuration pointing at a live account)
- **THEN** the bot SHALL be counted as failed with the "Trading disabled" reason, and no `rejected`
  decision SHALL be recorded
