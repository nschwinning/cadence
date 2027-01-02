## MODIFIED Requirements

### Requirement: Classify assets by universe membership

The system SHALL record the lists of every asset: a stock is in one or more stock universes or on the
watchlist, a crypto asset only in the Crypto universe. Manual and recommended additions SHALL join the
chosen universe. Membership and eligibility SHALL NOT change each other. Every internal read of a universe
SHALL contain only its own assets. Trading candidates SHALL also include the watchlist, if chosen,
and the Crypto universe, if the asset scope of an AI portfolio includes crypto.

#### Scenario: Existing assets are universe members

- **WHEN** the membership classification is introduced over an existing universe
- **THEN** every pre-existing universe stock SHALL be a member of the S&P 500 universe and continue to
  appear and behave exactly as before

#### Scenario: Manual and universe-recommendation adds are universe members

- **WHEN** an asset is added manually by ticker, or added by a universe-targeted recommendation run
- **THEN** the system SHALL persist the asset as a member of the universe the add or the run names

#### Scenario: Watchlist assets are excluded from universe reads

- **WHEN** a portfolio without the watchlist option or a bot reads trading candidates, or the recommender
  computes its exclusion/aggregate inputs
- **THEN** only assets of the universe concerned SHALL be included, and stocks that are only on the
  watchlist SHALL be excluded

#### Scenario: A watchlist asset can be an ineligible member

- **WHEN** a watchlist asset fails one or more maturity criteria (for example insufficient history or market
  capitalization)
- **THEN** the system SHALL still store it as a watchlist stock with its eligibility flag set to false and
  its per-criterion results recorded

#### Scenario: Portfolio that includes the watchlist

- **WHEN** a portfolio built with the watchlist option is rebalanced
- **THEN** watchlist assets SHALL be among its trading candidates

#### Scenario: Read a single asset

- **WHEN** a user opens an asset by its id or ticker
- **THEN** the system SHALL return it, whatever lists it is in

## REMOVED Requirements

### Requirement: Generate and persist an AI evaluation of the asset universe

**Reason**: The monthly update balances the stock universes, so nobody needs the AI's findings any more.

**Migration**: None. The stored evaluations are deleted.

### Requirement: Lazy-fill the evaluation on first read

**Reason**: The monthly update balances the stock universes, so nobody needs the AI's findings any more.

**Migration**: None. The stored evaluations are deleted.

### Requirement: Flag the evaluation as outdated when the universe changes

**Reason**: The monthly update balances the stock universes, so nobody needs the AI's findings any more.

**Migration**: None. The stored evaluations are deleted.

### Requirement: Read and refresh the asset universe evaluation via the API

**Reason**: The monthly update balances the stock universes, so nobody needs the AI's findings any more.

**Migration**: None. The stored evaluations are deleted.

### Requirement: Evaluations of several universes

**Reason**: The monthly update balances the stock universes, so nobody needs the AI's findings any more.

**Migration**: None. The stored evaluations are deleted.

### Requirement: Scope of the evaluation's suggestions

**Reason**: The monthly update balances the stock universes, so nobody needs the AI's findings any more.

**Migration**: None. The stored evaluations are deleted.
