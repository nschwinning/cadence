## ADDED Requirements

### Requirement: Dashboard portfolio behaviour section

The Dashboard SHALL render a "Portfolio behaviour" section directly after the range-scoped Performance section, showing how much the user's active AI portfolios overlap in their current holdings. It SHALL be marked as reflecting current holdings, and SHALL NOT react to the dashboard range selector or to the combined-equity chart's portfolio selection.

The section SHALL show:

- A **portfolio overlap** list with one row per pair of portfolios, in the order the system returns them (highest overlap first), each row naming both portfolios (each linking to that portfolio's page), the overlap as a percentage, and the number of shared names with the shared tickers visible.
- A **most commonly held** list with one row per ticker, showing the ticker, how many portfolios hold it, and the combined market value in the app's USD formatting.

When fewer than two AI portfolios hold positions, the section SHALL show an empty-state message explaining that overlap needs at least two portfolios with positions, instead of the lists. While the data is loading or unavailable, the section SHALL NOT block or hide the rest of the dashboard. The data SHALL refresh periodically but less often than the range-scoped overview.

#### Scenario: Pairs and common names render

- **WHEN** the Dashboard loads and three AI portfolios hold positions
- **THEN** the Portfolio behaviour section SHALL list the three portfolio pairs with their overlap percentages and shared names, and the tickers held by at least two of them with holder counts and combined values

#### Scenario: Portfolio names link to their pages

- **WHEN** the user selects a portfolio name in the overlap list
- **THEN** the app SHALL navigate to that portfolio's page

#### Scenario: Empty state with fewer than two invested portfolios

- **WHEN** the user has at most one AI portfolio with positions
- **THEN** the section SHALL show the empty-state message instead of the lists

#### Scenario: Independent of the range selector

- **WHEN** the user changes the dashboard range
- **THEN** the Portfolio behaviour section SHALL keep showing the same current-holdings figures and SHALL carry its current-holdings marking rather than a range indication

#### Scenario: Failure does not break the dashboard

- **WHEN** the holdings-overlap request fails
- **THEN** the rest of the dashboard SHALL still render
