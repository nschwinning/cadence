## ADDED Requirements

### Requirement: Balance summary per universe

The overview SHALL contain one balance summary for each universe that has a stock, with the name of the
universe, the S&P 500 first. Each summary SHALL count the stocks of its universe and crypto. The performers
SHALL be chosen from the assets of all universes, each once.

#### Scenario: Two universes

- **WHEN** both universes have stocks
- **THEN** the overview SHALL contain two named balance summaries and one list of best and worst performers

#### Scenario: Second universe is empty

- **WHEN** the S&P MidCap 400 universe has no stock
- **THEN** the overview SHALL contain only the balance summary of the S&P 500 universe

### Requirement: Composition metrics of one universe

The dashboard metrics SHALL accept a universe and then SHALL count only the assets of that universe,
including crypto. Without a universe they SHALL cover all universes and count each asset once.

#### Scenario: Metrics of the second universe

- **WHEN** a client requests the metrics for the S&P MidCap 400
- **THEN** the size, the eligibility split and the breakdowns SHALL describe only that universe

## MODIFIED Requirements

### Requirement: Universe balance and performers in the overview

The overview SHALL include universe-balance summaries and universe performers. Each balance summary SHALL describe the current composition of one universe independent of the selected range: the eligible versus ineligible split, the number of sectors represented, the largest sector's share, and the largest category's share. The performers SHALL list the best and worst tracked assets by market return over the selected range, each limited to a small fixed count, using per-asset market returns derived from stored price history; assets without enough history to produce a return for the range SHALL be excluded from the ranking.

#### Scenario: Balance summary is range-independent

- **WHEN** the overview is requested for any range
- **THEN** each universe-balance summary SHALL reflect the current composition (eligible/ineligible split, sectors represented, largest sector and category shares) regardless of the selected range

#### Scenario: Best and worst performers over the range

- **WHEN** the overview is requested for a range
- **THEN** it SHALL return the best and worst tracked assets by market return over that range, each capped at a small fixed count, excluding assets that lack enough stored history to produce a return for the range
