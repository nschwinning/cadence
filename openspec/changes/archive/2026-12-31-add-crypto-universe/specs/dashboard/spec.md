## MODIFIED Requirements

### Requirement: Balance summary per universe

The overview SHALL contain one balance summary for each universe that has an asset, with the name of the
universe, in the order S&P 500, S&P MidCap 400, Crypto. Each summary SHALL count only the assets of its
universe. The summary of Crypto SHALL contain no sector figures. The performers
SHALL be chosen from the assets of all universes, each once.

#### Scenario: Two universes

- **WHEN** both stock universes have stocks and the Crypto universe is empty
- **THEN** the overview SHALL contain two named balance summaries and one list of best and worst performers

#### Scenario: Second universe is empty

- **WHEN** the S&P MidCap 400 and the Crypto universe are empty
- **THEN** the overview SHALL contain only the balance summary of the S&P 500 universe

#### Scenario: Crypto

- **WHEN** the S&P 500 universe has 156 stocks and the Crypto universe has 4 assets
- **THEN** the overview SHALL contain a summary with 156 stocks and one for Crypto with 4 assets and their eligibility split

### Requirement: Composition metrics of one universe

The dashboard metrics SHALL accept any of the three universes and then SHALL count only its assets. Without a universe they SHALL cover all universes and count each asset once.

#### Scenario: Metrics of the second universe

- **WHEN** a client requests the metrics for the S&P MidCap 400
- **THEN** the size, the eligibility split and the breakdowns SHALL describe only that universe

#### Scenario: Metrics of a stock universe

- **WHEN** a client requests the metrics for the S&P 500 while the Crypto universe has assets
- **THEN** no crypto asset SHALL be counted

### Requirement: Universe balance and performers in the overview

The overview SHALL include universe-balance summaries and universe performers. Each balance summary SHALL describe the current composition of one universe independent of the selected range: the eligible versus ineligible split and, for a stock universe, the number of sectors represented and the largest sector's share. The performers SHALL list the best and worst tracked assets by market return over the selected range, each limited to a small fixed count, using per-asset market returns derived from stored price history; assets without enough history to produce a return for the range SHALL be excluded from the ranking.

#### Scenario: Balance summary is range-independent

- **WHEN** the overview is requested for any range
- **THEN** each universe-balance summary SHALL reflect the current composition (eligible/ineligible split, and for a stock universe sectors represented and largest sector share) regardless of the selected range

#### Scenario: Best and worst performers over the range

- **WHEN** the overview is requested for a range
- **THEN** it SHALL return the best and worst tracked assets by market return over that range, each capped at a small fixed count, excluding assets that lack enough stored history to produce a return for the range
