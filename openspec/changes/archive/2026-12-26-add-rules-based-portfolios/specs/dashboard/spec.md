# Spec Delta

## ADDED Requirements

### Requirement: Rules-based portfolios on the dashboard

The overview SHALL return rules-based portfolios alongside AI portfolios, bots and orchestrators, with
a kind of their own, and the dashboard SHALL badge them as rules-based instead of AI. The AI cost
breakdown SHALL leave them out, because they use no AI. The holdings overlap SHALL cover the user's
rules-based portfolios together with the AI portfolios.

#### Scenario: Leaderboard

- **WHEN** a user has an AI portfolio and a rules-based portfolio and opens the dashboard
- **THEN** both SHALL be listed, the first badged as AI and the second as rules

#### Scenario: AI cost breakdown

- **WHEN** a client requests the AI cost breakdown while a rules-based portfolio is active
- **THEN** the breakdown SHALL contain no row for it

#### Scenario: Shared holding

- **WHEN** an AI portfolio and a rules-based portfolio of the same user hold the same stock
- **THEN** the holdings overlap SHALL report the pair
