## MODIFIED Requirements

### Requirement: Target number of universe stocks

An administrator SHALL be able to set a target number of stocks for each stock universe and to turn it off: a
whole number from 55 to 400 for the S&P 500 and from 55 to 300 for the S&P MidCap 400. While a universe
has no target, the system SHALL NOT update it by itself. Every signed-in user SHALL be able to read the
targets. The Crypto universe SHALL have no target and SHALL never be changed by an update.

#### Scenario: No target

- **WHEN** no target was ever set and the scheduled job runs
- **THEN** the universe SHALL stay unchanged and no index list SHALL be loaded

#### Scenario: Outside the range

- **WHEN** an administrator submits 50 or 500 for the S&P 500, or 350 for the S&P MidCap 400
- **THEN** the system SHALL answer 422 and keep the previous target

#### Scenario: Not an administrator

- **WHEN** a user without the admin role submits a target
- **THEN** the system SHALL answer 403 and keep the previous target

#### Scenario: Crypto

- **WHEN** the S&P 500 universe has 131 stocks, the Crypto universe has 4 assets and the target is 130
- **THEN** the update SHALL count 131 and SHALL leave the Crypto universe alone

#### Scenario: Only one universe has a target

- **WHEN** the S&P 500 has the target 130 and the S&P MidCap 400 has none
- **THEN** only the S&P 500 universe SHALL be updated

### Requirement: Baseline index

Each stock universe SHALL have one baseline index: the S&P 500 or the S&P MidCap 400. The Crypto universe
SHALL have none. Every signed-in user SHALL
be able to read which index a universe uses. The system SHALL NOT offer a way to change it. In this
specification, "the universe" is the universe being updated and "the index" is its baseline index.

#### Scenario: Read the index

- **WHEN** a signed-in user reads the state of the monthly update of the S&P 500 universe, with or without a
  target
- **THEN** the answer SHALL name the S&P 500 as the baseline index

#### Scenario: Second universe

- **WHEN** a signed-in user reads the state of the monthly update of the S&P MidCap 400 universe
- **THEN** the answer SHALL name the S&P MidCap 400 as the baseline index
