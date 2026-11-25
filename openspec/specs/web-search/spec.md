# web-search Specification

## Purpose

Gives the recommender and AI-portfolio agents a single web-search tool whose
backend search provider is selectable by configuration, returning a normalised,
budget-capped set of trimmed results regardless of which provider is used.

## Requirements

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

### Requirement: Normalised trimmed search results

The system SHALL return search results in a single normalised, trimmed shape
that is independent of the selected provider: a capped list of organic results
each reduced to its title, link, and snippet — plus its date when the provider
supplies one — a capped list of at most 5 top stories (the provider's news block:
SerpAPI `top_stories`, Serper `topStories`) each reduced to its title, link,
source and date, plus any available answer-box and knowledge-graph snippet, and an
error field when the backend reports one. Absent blocks SHALL be omitted.
Downstream consumers (the stored research transcript and its display) SHALL see
the same result shape regardless of which provider produced the results.

#### Scenario: Results normalised across providers

- **WHEN** either provider returns raw results for a query
- **THEN** the system SHALL return the capped organic results as title/link/snippet entries plus any answer-box and knowledge-graph snippet, in the same shape for both providers

#### Scenario: Backend error surfaced

- **WHEN** the selected provider's backend reports an error for a query
- **THEN** the system SHALL return that error in the normalised result rather than raising it to the agent

#### Scenario: Top stories kept

- **WHEN** a provider's results include a top-stories news block
- **THEN** the normalised result SHALL include up to 5 of them with title, link, source and date,
  in the same shape for both providers

#### Scenario: Result dates kept

- **WHEN** an organic result carries a date
- **THEN** the normalised organic entry SHALL include that date

### Requirement: Provider-independent search budget and research log

The system SHALL enforce a per-run cap on the number of web searches and SHALL
record each performed search (its query, trimmed results, and any error) into
the run's research log, independently of which provider is selected. When the
per-run budget is exhausted, a further search SHALL return a budget-exhausted
result without contacting any provider.

#### Scenario: Budget exhaustion short-circuits the provider

- **WHEN** a run has exhausted its web-search budget and the agent searches again
- **THEN** the system SHALL return a budget-exhausted result without contacting the selected provider

#### Scenario: Searches recorded for the run

- **WHEN** a search is performed during a run with research recording active
- **THEN** the system SHALL append the query, trimmed results, and any error to the run's research log regardless of the selected provider
