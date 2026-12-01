# price-history delta — fix-stale-equity-close-in-snapshots

## MODIFIED Requirements

### Requirement: Daily price-history ingestion

The system SHALL append the latest available daily closes for all tracked assets on a recurring daily schedule, triggered alongside the existing daily rebalancing cron **and additionally alongside the pre-snapshot benchmark ingestion that runs after the US equity close**, so that the end-of-day value snapshot can price equities at the same day's official close rather than the previous day's. Ingestion SHALL be idempotent with respect to dates already stored — re-ingesting a date SHALL overwrite the stored close, so a possibly-preliminary after-close bar is corrected by the next morning's ingestion — and SHALL be resilient to per-asset provider failures, continuing to ingest the remaining assets when one asset cannot be fetched. A failure of the after-close asset ingestion SHALL NOT abort the benchmark ingestion it runs alongside, nor the subsequent snapshot.

#### Scenario: Daily append of latest closes

- **WHEN** the daily ingestion runs
- **THEN** the system SHALL fetch and store each tracked asset's latest available closes that are not already stored, leaving previously stored points intact

#### Scenario: After-close ingestion makes the same day's close available to the snapshot

- **WHEN** the after-close ingestion slot runs following a completed trading day
- **THEN** the system SHALL store that trading day's close for each tracked asset the provider returns it for, before the end-of-day snapshot values sessions

#### Scenario: Re-ingesting a date overwrites the stored close

- **WHEN** ingestion runs more than once covering the same date for an asset
- **THEN** the system SHALL retain a single stored close for that asset and date, reflecting the latest fetch

#### Scenario: One asset fails to fetch

- **WHEN** the provider fails to return data for a single asset during daily ingestion
- **THEN** the system SHALL continue ingesting the remaining assets and SHALL NOT abort the whole run

#### Scenario: After-close asset ingestion failure does not break benchmarks or the snapshot

- **WHEN** the after-close asset ingestion fails entirely (for example, the provider is unreachable)
- **THEN** the system SHALL still complete the benchmark ingestion it runs alongside, and the subsequent end-of-day snapshot SHALL still run (falling back per the valuation rules)
