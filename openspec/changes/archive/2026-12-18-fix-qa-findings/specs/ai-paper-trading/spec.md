## ADDED Requirements

### Requirement: Single-class builds store no asset-class cap

When an AI portfolio is built with the risk guardrails enabled and an asset scope of stocks only or crypto only, the system SHALL persist no maximum percentage per asset class for the session, whatever per-class value the build request carries; the other guardrail parameters SHALL be persisted as requested (or defaulted) unchanged. A build whose asset scope is both SHALL keep the existing behaviour: the requested per-class cap, or the configured default when none is given. A session that persisted no per-class cap SHALL apply no per-class limit, including after its scope is later widened to both.

#### Scenario: Stocks-only build drops the class cap

- **WHEN** a user builds a stocks-only AI portfolio with guardrails enabled and a maximum per asset class of 60%
- **THEN** the created session SHALL have the guardrails enabled with no maximum per asset class, and its other guardrail parameters as requested

#### Scenario: Two-class build keeps the default class cap

- **WHEN** a user builds an AI portfolio whose asset scope is both with guardrails enabled and no maximum per asset class given
- **THEN** the created session SHALL persist the configured default maximum per asset class

### Requirement: Equity class-share tickers at the brokerage boundary

The system SHALL translate an equity's canonical ticker to the brokerage's symbol form before every brokerage market-data or position lookup — single-symbol quotes (including the last-trade fallback), batched quotes, and single-position lookups — in the same way it already does for orders and crypto, so that a class-share ticker such as `BRK-B` is requested as `BRK.B`. Batched quote results SHALL be returned keyed by the canonical ticker the caller asked for. Tickers that need no translation SHALL be requested unchanged.

#### Scenario: A class-share equity can be priced

- **WHEN** the system requests a quote for `BRK-B`
- **THEN** the brokerage SHALL be asked for `BRK.B` and the returned price SHALL be attributed to `BRK-B`

#### Scenario: Batched quotes keep canonical keys

- **WHEN** the system requests batched quotes for `AAPL` and `BRK-B`
- **THEN** the brokerage SHALL be asked for `AAPL` and `BRK.B`, and the result SHALL be keyed by `AAPL` and `BRK-B`

#### Scenario: A class-share position can be looked up

- **WHEN** the system looks up the account position in `BRK-B`
- **THEN** the brokerage SHALL be asked for the position in `BRK.B`
