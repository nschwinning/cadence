## MODIFIED Requirements

### Requirement: Configurable web-search provider

The system SHALL expose a web-search capability to its agents whose backend search provider is
taken from the key set the agent run uses: the owner's key set for work on owned objects, or the
platform key set for shared jobs. At least SerpAPI and Serper SHALL be supported. A search SHALL
authenticate with that set's key for its provider. When the run's key set has no web-search key,
a search SHALL fail with a clear error saying that no web-search key is set, rather than silently
returning nothing. When the stored provider is not a recognised provider, a search SHALL fail
with a clear error naming the unrecognised value. Changing the provider SHALL NOT require any
code change. Searches SHALL NOT use a key from the deployment settings.

#### Scenario: Provider selection drives the backend

- **WHEN** the run's key set holds a Serper key and a search runs
- **THEN** the system SHALL query the Serper backend using that Serper key, and SHALL NOT query
  SerpAPI

#### Scenario: SerpAPI remains available

- **WHEN** the run's key set holds a SerpAPI key and a search runs
- **THEN** the system SHALL query the SerpAPI backend using that SerpAPI key

#### Scenario: Missing key for the selected provider

- **WHEN** a search runs while the run's key set has no web-search key
- **THEN** the system SHALL fail with an error saying that no web-search key is set, and SHALL
  NOT attempt the request

#### Scenario: Unrecognised provider value

- **WHEN** a search runs while the stored provider is an unrecognised value
- **THEN** the system SHALL fail with an error naming the unrecognised provider value

#### Scenario: Owner's key used

- **WHEN** Alice's portfolio is rebalanced and its agent searches the web
- **THEN** the search SHALL use Alice's web-search key
