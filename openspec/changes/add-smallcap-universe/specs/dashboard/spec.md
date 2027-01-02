## MODIFIED Requirements

### Requirement: Balance summary per universe

The overview SHALL contain one balance summary for each universe that has an asset, with the name of the
universe, in the order S&P 500, S&P MidCap 400, S&P SmallCap 600, Crypto. Each summary SHALL count only the
assets of its universe. The summary of Crypto SHALL contain no sector figures. The performers SHALL be chosen
from the assets of all universes, each once.

#### Scenario: Two universes

- **WHEN** only the S&P 500 and the S&P MidCap 400 universe have assets
- **THEN** the overview SHALL contain two named balance summaries and one list of best and worst performers

#### Scenario: Second universe is empty

- **WHEN** every universe except the S&P 500 is empty
- **THEN** the overview SHALL contain only the balance summary of the S&P 500 universe

#### Scenario: Crypto

- **WHEN** the S&P 500 universe has 156 stocks and the Crypto universe has 4 assets
- **THEN** the overview SHALL contain a summary with 156 stocks and one for Crypto with 4 assets and their eligibility split

#### Scenario: All universes

- **WHEN** all four universes have assets
- **THEN** the overview SHALL contain four summaries, with the S&P SmallCap 600 between the S&P MidCap 400 and Crypto

### Requirement: Composition metrics of one universe

The dashboard metrics SHALL accept any of the four universes and then SHALL count only its assets. Without a universe they SHALL cover all universes and count each asset once.

#### Scenario: Metrics of the second universe

- **WHEN** a client requests the metrics for the S&P MidCap 400
- **THEN** the size, the eligibility split and the breakdowns SHALL describe only that universe

#### Scenario: Metrics of a stock universe

- **WHEN** a client requests the metrics for the S&P 500 while the Crypto universe has assets
- **THEN** no crypto asset SHALL be counted
