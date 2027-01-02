## MODIFIED Requirements

### Requirement: Target size of the watchlist

An administrator SHALL be able to set the target size of the watchlist as a whole percentage from 1 to 50
of the number of stocks in the S&P 500 universe, and to turn it off. The target number of
stocks SHALL be that percentage of the current S&P 500 universe, rounded to the nearest whole number and
at least 1. While no target is set, the system SHALL NOT update the watchlist by itself. Every signed-in
user SHALL be able to read the target.

#### Scenario: Target follows the universe

- **WHEN** the target is 10% and the S&P 500 universe has 135 stocks
- **THEN** the target size SHALL be 14 stocks

#### Scenario: No target

- **WHEN** no target was ever set and the scheduled job runs
- **THEN** the watchlist SHALL stay unchanged and no AI call SHALL be made

#### Scenario: Outside the range

- **WHEN** an administrator submits 0 or 60
- **THEN** the system SHALL answer 422 and keep the previous target

#### Scenario: Not an administrator

- **WHEN** a user without the admin role submits a target
- **THEN** the system SHALL answer 403 and keep the previous target

#### Scenario: Second universe

- **WHEN** the target is 10%, the S&P 500 universe has 135 stocks and the S&P MidCap 400 universe has 130 stocks
- **THEN** the target size SHALL be 14 stocks

#### Scenario: Crypto does not count

- **WHEN** the target is 20%, the S&P 500 universe has 156 stocks and the Crypto universe has 4 assets
- **THEN** the target size SHALL be 31 stocks
