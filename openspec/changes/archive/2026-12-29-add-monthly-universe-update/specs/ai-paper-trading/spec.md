# Spec Delta

## ADDED Requirements

### Requirement: No stock discovery while the universe has a target

While a target number of universe stocks is set, a stock proposed by an AI portfolio that is not yet an
asset SHALL NOT be added to the universe and SHALL NOT be bought. The rebalance SHALL continue with the
other targets. Discovery of crypto SHALL stay unchanged.

#### Scenario: New stock with a target

- **WHEN** the AI proposes a stock that is not in the universe while the target is 130
- **THEN** the stock SHALL NOT be added or bought, and the rebalance SHALL finish

#### Scenario: No target

- **WHEN** the AI proposes a new tradable stock while no target is set
- **THEN** the stock SHALL be added as before
