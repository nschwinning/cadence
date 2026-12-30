## MODIFIED Requirements

### Requirement: Starting a backtest run

A user SHALL be able to start a run by choosing one or more bot presets, one or more bar sizes (5 minutes,
1 hour, 1 day), a set of eligible stocks of any universe or all eligible stocks of one universe (by
default the S&P 500), a period, a starting capital, the fee and slippage, the share of the period kept for
testing, and the price feed. The run SHALL be queued and processed in the background. The chosen settings
and the sizing rules in force SHALL be stored with the run.

#### Scenario: Run accepted

- **WHEN** a user starts a run with two presets, two bar sizes, ten stocks and one year
- **THEN** the system SHALL answer 202 with a queued run that will produce four combinations

#### Scenario: Whole universe

- **WHEN** a user starts a run for the whole S&P MidCap 400 universe
- **THEN** the run SHALL store the stocks of that universe that were eligible when it was started

#### Scenario: Missing Alpaca keys

- **WHEN** a user without Alpaca keys starts a run
- **THEN** the system SHALL refuse it, name the missing keys and create no run
