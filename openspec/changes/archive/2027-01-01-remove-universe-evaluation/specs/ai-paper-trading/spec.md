## MODIFIED Requirements

### Requirement: Attribute portfolio-scoped AI spend to its session

A rebalance or initial-allocation run SHALL tag the LLM spend it generates with the originating paper-trading session and its portfolio, so the proxy's spend record can be attributed to that session. Runs that are not portfolio-scoped (the global recommender runs) SHALL NOT be attributed to any session or portfolio.

#### Scenario: Rebalance run tags its spend with the session and portfolio

- **WHEN** a rebalance (or initial-allocation) run executes while the model gateway is enabled
- **THEN** the spend recorded by the proxy for that run carries the session id and portfolio id (alongside the run trace id) as structured metadata

#### Scenario: Global runs are not attributed to a portfolio

- **WHEN** a recommender run executes
- **THEN** its spend is NOT tagged with any session id or portfolio id

#### Scenario: Attribution is inert when the gateway is disabled

- **WHEN** the model gateway is disabled (no proxy configured)
- **THEN** a rebalance run proceeds unchanged and stamps no spend metadata
