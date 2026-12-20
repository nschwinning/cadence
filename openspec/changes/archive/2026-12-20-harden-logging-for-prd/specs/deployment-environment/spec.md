## ADDED Requirements

### Requirement: No source auto-reload outside DEV

The backend SHALL restart on source changes only in an environment that explicitly enables
auto-reload, which the DEV example environment file SHALL do. QA and PRD SHALL run the backend
without auto-reload, so a change to files on the host cannot restart it while scheduled jobs or
orders are in flight.

#### Scenario: QA source file touched

- **WHEN** a source file in QA's checkout changes while the backend runs
- **THEN** the backend SHALL keep running the code it started with

#### Scenario: DEV keeps hot reload

- **WHEN** DEV's environment file enables auto-reload and a source file changes
- **THEN** the backend SHALL reload
