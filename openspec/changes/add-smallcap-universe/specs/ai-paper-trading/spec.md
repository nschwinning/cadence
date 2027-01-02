## MODIFIED Requirements

### Requirement: Benchmark index catalog

The system SHALL offer a fixed catalog of benchmark indexes to compare a session with: S&P 500, Dow Jones
Industrial Average, NYSE Composite, Nasdaq Composite, Nasdaq-100, Russell 2000, S&P 100, S&P MidCap 400,
S&P SmallCap 600 and Wilshire 5000. Each entry SHALL have a stable identifier, a display name and the
market-data symbol of its prices. A client SHALL be able to read the catalog. A session SHALL reference a
benchmark only by its identifier; a value outside the catalog SHALL be rejected.

#### Scenario: Read the benchmark catalog

- **WHEN** a client requests the benchmark catalog
- **THEN** the system SHALL return the fixed set of benchmark indexes, each with its identifier and display name

#### Scenario: Only catalog benchmarks are accepted

- **WHEN** a request selects a benchmark identifier that is not in the catalog
- **THEN** the system SHALL reject the request rather than accept an unknown benchmark

#### Scenario: Compare with small companies

- **WHEN** a user selects the S&P SmallCap 600 as the benchmark of a portfolio
- **THEN** the portfolio SHALL be compared with the stored closing prices of that index
