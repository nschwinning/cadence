## ADDED Requirements

### Requirement: Orchestrators use the S&P 500 universe

A bot orchestrator SHALL choose the stocks of its bots from the S&P 500 universe only. Its briefing SHALL
contain no stock that is only in another universe or on the watchlist, and a decision that names such a
stock SHALL be handled like one that names an unknown stock.

#### Scenario: Briefing

- **WHEN** the S&P MidCap 400 universe has 130 stocks and an orchestrator runs
- **THEN** its briefing SHALL contain only stocks of the S&P 500 universe
