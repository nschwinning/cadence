## MODIFIED Requirements

### Requirement: Platform key set

Admins SHALL manage the platform key set (AI providers, web search and Alpaca) on the Admin page,
with the same masking and verification as user keys. Only the following shared jobs SHALL use the
platform key set:

- asset recommendation runs;
- broker asset lookups when adding an asset;
- bot summaries;
- market-calendar checks for scheduled jobs.

#### Scenario: Recommendation run uses platform keys

- **WHEN** an admin starts an asset recommendation run
- **THEN** its AI calls, web searches and broker lookups SHALL use the platform key set,
  regardless of the admin's own keys

#### Scenario: Platform keys missing

- **WHEN** a shared job needs a platform key that is not set
- **THEN** the job SHALL be refused or fail with a message that names the missing platform key

#### Scenario: Non-admins cannot manage platform keys

- **WHEN** a trader asks to change the platform key set
- **THEN** the request SHALL be refused with 403
