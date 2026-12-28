# Spec Delta

## MODIFIED Requirements

### Requirement: Classify assets by universe membership

The system SHALL record a **membership** for every asset that is one of
`universe` (the tradable, curated universe) or `watchlist` (an emerging,
tracked candidate that only portfolios including the watchlist may trade). Membership SHALL default to `universe`:
manual adds and universe-recommendation additions SHALL create `universe`
assets, and every asset existing before this change SHALL be treated as a
`universe` member. Membership SHALL be **orthogonal to eligibility** — a
watchlist asset is still evaluated and carries an eligibility flag; its
membership does not change its eligibility and its eligibility does not change
its membership.

Every internal read of "the asset universe" SHALL be restricted to `universe`
members so that watchlist assets never participate as trading candidates, in the
recommender's exclusion/aggregate inputs, or in the universe evaluation. The only
exception SHALL be a portfolio whose user chose to include watchlist assets: its
trading candidates also contain them. Reading
or deleting a single asset by id/ticker SHALL work regardless of its membership.

#### Scenario: Existing assets are universe members

- **WHEN** the membership classification is introduced over an existing universe
- **THEN** every pre-existing asset SHALL be a `universe` member and continue to
  appear and behave exactly as before

#### Scenario: Manual and universe-recommendation adds are universe members

- **WHEN** an asset is added manually by ticker, or added by a universe-targeted
  recommendation run
- **THEN** the system SHALL persist it as a `universe` member

#### Scenario: Watchlist assets are excluded from universe reads

- **WHEN** a portfolio without the watchlist option or a bot reads trading candidates, the recommender
  computes its exclusion/aggregate inputs, or the universe evaluation summarizes
  the universe
- **THEN** only `universe` members SHALL be included and `watchlist` members
  SHALL be excluded

#### Scenario: A watchlist asset can be an ineligible member

- **WHEN** a watchlist asset fails one or more maturity criteria (for example
  insufficient history or market capitalization)
- **THEN** the system SHALL still store it as a `watchlist` member with its
  eligibility flag set to false and its per-criterion results recorded

#### Scenario: Portfolio that includes the watchlist

- **WHEN** a portfolio built with the watchlist option is rebalanced
- **THEN** watchlist assets SHALL be among its trading candidates
