## MODIFIED Requirements

### Requirement: Admin recommender model card

The Admin page SHALL include a "Recommender model" card that shows the effective recommender model by display
name with its source (admin setting or environment default). The administrator SHALL be able to choose and
save another model from the catalog models that are not retired. While saving, the card SHALL show progress;
on failure it SHALL show an error and keep the previous value. When the effective model is retired, the card
SHALL warn that recommendation runs without a chosen model and bot summaries fail until another one is saved.

#### Scenario: Card shows the effective model and source

- **WHEN** an administrator opens the Admin page
- **THEN** the card SHALL show the effective model's name and whether it comes from the admin setting or the environment

#### Scenario: Save a new model

- **WHEN** the administrator selects a non-retired model and saves
- **THEN** the app SHALL send the change, show the new model as effective with source admin setting, and refresh the Health data

#### Scenario: Retired models are not selectable

- **WHEN** the select is opened
- **THEN** it SHALL NOT offer retired models

#### Scenario: Retired effective model warns

- **WHEN** the effective recommender model is retired
- **THEN** the card SHALL show the warning

#### Scenario: Non-admin does not see the card

- **WHEN** a non-administrator uses the app
- **THEN** the Admin page and its recommender-model card SHALL NOT be available to them

### Requirement: Universe switch on the Assets page

The Assets page SHALL let the user switch between the S&P 500, the S&P MidCap 400 and Crypto. The name of
the shown universe and its index, if it has one, SHALL be visible, and every section of the page SHALL
refer to it. The chosen universe SHALL be part of the page address, so that a reload and a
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

### Requirement: Crypto universe on the Assets page

For the Crypto universe the Assets page SHALL show adding, recommendations and the asset
list with search and sorting. It SHALL say that Crypto follows no index and is not updated automatically.
It SHALL NOT show a monthly update, a sector chart, sector filter or column, or pins.

#### Scenario: Open the Crypto universe

- **WHEN** a user chooses Crypto on the Assets page
- **THEN** the page SHALL list only crypto assets and SHALL say that this universe has no index and no monthly update

#### Scenario: Add crypto

- **WHEN** a user adds `ETH-USD` while Crypto is shown
- **THEN** the UI SHALL request to add it to the Crypto universe

#### Scenario: Wrong universe

- **WHEN** a user adds `ETH-USD` while the S&P 500 is shown
- **THEN** the page SHALL show the reason and name the Crypto universe

## REMOVED Requirements

### Requirement: Asset universe AI evaluation panel

**Reason**: The monthly update balances the stock universes, so nobody needs the AI's findings any more.

**Migration**: None. The stored evaluations are deleted.
