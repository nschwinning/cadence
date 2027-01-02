## MODIFIED Requirements

### Requirement: Universe switch on the Assets page

The Assets page SHALL let the user switch between the S&P 500, the S&P MidCap 400, the S&P SmallCap 600 and
Crypto. The name of the shown universe and its index, if it has one, SHALL be visible, and every section of
the page SHALL refer to it. The chosen universe SHALL be part of the page address, so that a reload and a
link keep it. Without a choice it SHALL be the S&P 500.

#### Scenario: Switch the universe

- **WHEN** a user chooses the S&P MidCap 400 on the Assets page
- **THEN** every section of the page SHALL show that universe

#### Scenario: Empty universe

- **WHEN** a user opens a stock universe without stocks
- **THEN** the page SHALL say that it has no stocks yet and that setting a target fills it

#### Scenario: Back from a detail page

- **WHEN** a user opens a stock from the S&P MidCap 400 list and returns
- **THEN** the page SHALL still show the S&P MidCap 400

#### Scenario: Empty Crypto universe

- **WHEN** a user opens the Crypto universe while it is empty
- **THEN** the page SHALL say that it has no assets yet and that they can be added or recommended

#### Scenario: Reload with Crypto

- **WHEN** a user reloads the page while Crypto is shown
- **THEN** the page SHALL still show Crypto

#### Scenario: Switch on a phone

- **WHEN** a user opens the Assets page on a narrow screen
- **THEN** all four universes SHALL be readable and selectable without scrolling the page sideways

### Requirement: No category figures on the Assets page

The Assets page SHALL show no chart, filter or column by category, because all assets of a universe have
the same one.

#### Scenario: Any universe

- **WHEN** a user opens any of the four universes
- **THEN** the page SHALL offer no category filter and SHALL show no category chart or column

### Requirement: Choosing the universe of a portfolio

The build forms for AI and rules-based portfolios SHALL let the user choose one stock universe, with the
S&P 500 preselected. Each choice SHALL show its number of eligible stocks and say in plain words what kind of
companies it holds. The form SHALL say that the choice cannot be changed later. A universe without eligible
stocks SHALL be disabled with the reason. The choice SHALL be hidden for a crypto-only portfolio.

#### Scenario: Build a MidCap portfolio

- **WHEN** a user chooses the S&P MidCap 400 and submits the form
- **THEN** the UI SHALL request a portfolio with that universe

#### Scenario: Universe is empty

- **WHEN** the S&P MidCap 400 universe has no eligible stock
- **THEN** its choice SHALL be disabled and SHALL say that it has no stocks yet

#### Scenario: Benchmark suggestion

- **WHEN** a user chooses the S&P MidCap 400 and has not changed the benchmark
- **THEN** the form SHALL select the S&P MidCap 400 benchmark, and the user SHALL be able to change it

#### Scenario: Stocks and crypto

- **WHEN** a user chooses stocks and crypto in the AI form
- **THEN** the form SHALL say that the portfolio uses the chosen stock universe and the Crypto universe

#### Scenario: Crypto only

- **WHEN** a user chooses crypto only in the AI form
- **THEN** the form SHALL hide the choice of a stock universe and SHALL say that crypto comes from the Crypto universe

#### Scenario: SmallCap portfolio

- **WHEN** a user chooses the S&P SmallCap 600 and has not changed the benchmark
- **THEN** the form SHALL describe it as small US companies and SHALL select the S&P SmallCap 600 benchmark
