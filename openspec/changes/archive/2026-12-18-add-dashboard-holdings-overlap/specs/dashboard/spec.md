## ADDED Requirements

### Requirement: Holdings overlap between AI portfolios

The system SHALL provide a read-only endpoint returning how much the caller's active AI-managed paper-trading sessions (AI portfolios) overlap in their **current** holdings. It SHALL cover only the caller's own active AI portfolios — the same set the dashboard overview aggregates as AI sessions — and SHALL NOT include strategy bots or bot orchestrators. It SHALL NOT take a range parameter: it reflects current holdings only.

Each portfolio's holdings SHALL be its open ledger positions valued at market the same way the portfolio's own value is (live quotes, the last official close for equities while the market is closed, average cost when no price is available, and average cost when the brokerage is unreachable). A position's **weight** SHALL be its market value divided by the portfolio's total invested value (the sum of its positions' market values), so cash held by a portfolio does not reduce its overlap. Tickers SHALL be compared case-insensitively after the app's ticker normalisation.

The response SHALL contain:

- **Pairs**: one entry for every unordered pair of portfolios that both hold at least one position, carrying both portfolios' ids and labels, the **weight overlap** — the sum over the tickers both hold of the smaller of the two weights, a fraction in [0, 1] — the number of shared tickers, and the shared tickers sorted alphabetically. Pairs with no shared ticker SHALL be included with an overlap of 0. Pairs SHALL be ordered by overlap descending, then shared-ticker count descending, then by the two labels.
- **Common holdings**: the tickers held by at least two portfolios, each with the number of portfolios holding it and the combined market value across them, ordered by holder count descending, then combined market value descending, then ticker ascending, limited to the first 10.
- The number of portfolios considered and how many of them hold positions.

A portfolio with no open positions SHALL be counted but SHALL NOT appear in any pair or contribute to any common holding. When fewer than two portfolios hold positions, the pairs and common holdings SHALL be empty rather than an error.

#### Scenario: Identical portfolios overlap fully

- **WHEN** two active AI portfolios each hold exactly A and B at the same weights
- **THEN** their pair SHALL have an overlap of 1.0 and two shared tickers, A and B

#### Scenario: Disjoint portfolios

- **WHEN** one portfolio holds only A and B and another holds only C
- **THEN** their pair SHALL be present with an overlap of 0 and no shared tickers

#### Scenario: Partial overlap uses the smaller weight

- **WHEN** portfolio X holds A at 60% and B at 40% of its invested value, and portfolio Y holds A at 30% and C at 70%
- **THEN** the X–Y pair SHALL have an overlap of 0.3 and one shared ticker, A

#### Scenario: Cash does not dilute overlap

- **WHEN** two portfolios hold the same single ticker, one with half its value in cash and one fully invested
- **THEN** their pair SHALL have an overlap of 1.0

#### Scenario: Most commonly held names

- **WHEN** three portfolios hold A, two hold B, and only one holds C
- **THEN** the common holdings SHALL list A (3 portfolios) before B (2 portfolios), each with its combined market value, and SHALL NOT list C

#### Scenario: Ties ordered by combined value then ticker

- **WHEN** two tickers are each held by the same number of portfolios
- **THEN** the one with the larger combined market value SHALL be listed first, and equal values SHALL be ordered by ticker

#### Scenario: Fewer than two portfolios with positions

- **WHEN** the caller has one active AI portfolio with positions and another that is all cash
- **THEN** the response SHALL report two portfolios, one with positions, and empty pairs and common holdings

#### Scenario: Only the caller's AI portfolios

- **WHEN** the caller requests holdings overlap while another user's active AI portfolio and the caller's own strategy bots exist
- **THEN** the response SHALL consider only the caller's own active AI portfolios

#### Scenario: Brokerage unreachable

- **WHEN** the brokerage cannot be reached while holdings overlap is requested
- **THEN** the system SHALL value the positions at average cost and still return the overlap rather than an error
