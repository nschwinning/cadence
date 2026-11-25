# api-credentials Specification

## Purpose

Let every user bring their own provider keys (Alpaca, OpenAI, Anthropic, Serper or SerpAPI,
Pushover), keep them encrypted, and run each user's portfolios, bots and orchestrators on those
keys alone; shared jobs run on an admin-managed platform key set.

## Requirements

### Requirement: Key sets

The system SHALL keep one key set per user and one platform key set. A key set SHALL hold at most
one entry per provider:

- Alpaca: a key id and a secret;
- OpenAI: an API key;
- Anthropic: an API key;
- web search: a provider (Serper or SerpAPI) and an API key;
- Pushover: a user key and an application token.

Stored secret values SHALL be encrypted with a deployment secret that is not kept in the
database. They SHALL never be returned by any API, written to logs or included in an error
message.

The readable view of an entry SHALL contain only:

- the provider;
- whether it is set;
- the last four characters of its main key;
- the web-search provider, if any;
- when it was last saved;
- the result of the last verification.

#### Scenario: Keys are never returned

- **WHEN** a user saves an OpenAI key and then reads their key set
- **THEN** the response SHALL show OpenAI as set with the last four characters of the key, and
  SHALL NOT contain the key itself

#### Scenario: Encrypted at rest

- **WHEN** the stored key rows are read directly from the database
- **THEN** no secret value SHALL appear in plain text

#### Scenario: Missing deployment secret

- **WHEN** stored keys exist but the deployment secret is not configured or cannot decrypt them
- **THEN** the system SHALL refuse to start, with an error that names the missing or wrong
  secret and does not contain any key

### Requirement: Managing one's own keys

A signed-in user with the `trader` role SHALL be able to set, replace and remove each provider's
entry in their own key set from the Settings page. A `viewer` SHALL be able to see the masked
status of their keys but SHALL NOT change them. No user SHALL be able to read or change another
user's key set, admins included.

When a key is saved, the system SHALL verify it with the provider where a free, read-only check
exists, and SHALL refuse to save a key the provider rejects:

- Alpaca: read the account;
- OpenAI and Anthropic: list the models;
- Pushover: validate the user key.

A web-search key SHALL be saved unverified, because a check would spend a search credit.

#### Scenario: Valid Alpaca keys saved

- **WHEN** a trader saves Alpaca keys that the broker accepts on the deployment's configured
  endpoint
- **THEN** the keys SHALL be stored and shown as set and verified

#### Scenario: Rejected key not saved

- **WHEN** a trader saves an Anthropic key that the provider rejects
- **THEN** the system SHALL refuse with a message naming the provider, and SHALL keep any
  previously stored Anthropic key unchanged

#### Scenario: Alpaca keys for the wrong mode

- **WHEN** a trader on a paper deployment saves Alpaca keys that only the live endpoint accepts
- **THEN** the system SHALL refuse to save them and SHALL say that the keys belong to a live
  account

#### Scenario: Admin cannot read another user's keys

- **WHEN** an admin asks for another user's key set
- **THEN** the system SHALL not provide it

### Requirement: Platform key set

Admins SHALL manage the platform key set (AI providers, web search and Alpaca) on the Admin page,
with the same masking and verification as user keys. Only the following shared jobs SHALL use the
platform key set:

- universe evaluation;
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

### Requirement: Work runs on its owner's keys

Every operation on a portfolio, paper-trading session, bot or orchestrator SHALL use the key set
of that object's owner, whether it is started by a request or by a scheduled job:

- broker calls, market bars and news use the owner's Alpaca keys;
- AI runs use the owner's key for the run model's provider;
- web searches use the owner's web-search key;
- notifications use the owner's Pushover key, and are skipped silently when there is none.

The system SHALL NOT fall back to another user's keys or to the platform key set for such work.

#### Scenario: Two users trade on their own accounts

- **WHEN** Alice and Bob each run a bot and both bots buy in the same tick
- **THEN** Alice's order SHALL be placed with Alice's Alpaca keys, Bob's order with Bob's, and
  each order SHALL be recorded against its owner's account

#### Scenario: Admin reads another user's session

- **WHEN** an admin opens another user's session, which shows live broker figures
- **THEN** those figures SHALL be read with the session owner's keys

#### Scenario: No Pushover key

- **WHEN** a daily snapshot completes for a user without a Pushover key
- **THEN** no notification SHALL be sent and the snapshot SHALL still succeed

### Requirement: Read-only without keys

An action that needs a key its user does not have SHALL be refused with a conflict response
before anything is changed. The response SHALL name the missing providers. The web application
SHALL show "Add your keys in Settings" with a link to the Settings page. The actions that need
keys are:

- building, rebalancing, closing or changing a portfolio: Alpaca, plus AI where an AI run is
  involved;
- deploying, stopping or flattening a bot: Alpaca;
- creating or running an orchestrator: Alpaca and AI.

An AI action SHALL need the key of the provider of the model it uses. Reading one's own data SHALL
always remain possible; live broker figures are then reported as unavailable.

The web application SHALL show a banner while the user's Alpaca key, or both AI provider keys,
are missing. Model choices SHALL be limited to the providers the user has keys for.

#### Scenario: Build without an AI key

- **WHEN** a user with Alpaca keys but no OpenAI key builds a portfolio on an OpenAI model
- **THEN** the request SHALL be refused with a conflict naming OpenAI, and no portfolio SHALL be
  created

#### Scenario: New user browses

- **WHEN** a new user without any keys opens the portfolios page
- **THEN** the page SHALL load, and the build action SHALL lead to the Settings prompt

#### Scenario: Model list follows the keys

- **WHEN** a user has only an Anthropic key and opens the model choice
- **THEN** only Anthropic models SHALL be offered

### Requirement: Scheduled jobs per owner

Scheduled jobs that work on owned objects SHALL group that work by owner and run each owner's
part with that owner's keys:

- daily rebalances;
- crypto rebalances;
- reconciliation;
- snapshots;
- stop-loss scans;
- bot ticks and daily bot snapshots;
- orchestrator runs.

When an owner lacks a key the work needs, that owner's part SHALL be skipped, the job SHALL
record the skipped owner and the reason, and the other owners' work SHALL continue. A failure in
one owner's part SHALL NOT stop the others.

#### Scenario: One owner without keys

- **WHEN** the daily rebalance runs for Alice (keys set) and Bob (no Alpaca keys)
- **THEN** Alice's sessions SHALL be rebalanced, Bob's sessions SHALL be skipped with the reason
  "missing Alpaca keys", and the job SHALL complete

#### Scenario: Owner's broker unreachable

- **WHEN** Alice's Alpaca account cannot be reached during a bot tick
- **THEN** Alice's bots SHALL be recorded as failed for that tick, and Bob's bots SHALL still be
  processed

### Requirement: Alpaca key change while trading

A user SHALL NOT be able to replace or remove their Alpaca keys while they have any of the
following:

- an open paper-trading session with positions or pending orders;
- an active bot;
- an active orchestrator.

The refusal SHALL name what is still open. Changing any other provider's key SHALL be allowed at
any time.

#### Scenario: Change blocked by an active bot

- **WHEN** a user with an active bot tries to replace their Alpaca keys
- **THEN** the request SHALL be refused, naming the active bot, and the stored keys SHALL remain
  unchanged

#### Scenario: Change allowed once everything is closed

- **WHEN** the user has stopped all bots and orchestrators and closed all sessions
- **THEN** replacing the Alpaca keys SHALL succeed

#### Scenario: AI key change while trading

- **WHEN** a user with active bots replaces their OpenAI key
- **THEN** the change SHALL succeed

### Requirement: Import of the deployment's existing keys

On the first start after this capability is introduced, when neither the legacy owner's key set
nor the platform key set holds any key, the system SHALL copy the keys still configured in the
deployment settings once into both sets:

- Alpaca, OpenAI, Anthropic, the configured web-search provider and its key;
- Pushover, into the legacy owner's set only.

After that, the system SHALL NOT read provider keys from the deployment settings at runtime. It
SHALL log once, without any key, that the settings can now be removed. The import SHALL NOT run
again, even when the sets are later emptied.

#### Scenario: Existing deployment upgraded

- **WHEN** a deployment with Alpaca, OpenAI and Pushover keys in its settings starts the new
  version for the first time
- **THEN** the legacy owner's key set SHALL hold those keys, the platform key set SHALL hold the
  Alpaca and OpenAI keys, and existing portfolios and bots SHALL keep trading on the same Alpaca
  account

#### Scenario: Import runs once

- **WHEN** an admin later removes all platform keys and the backend restarts
- **THEN** no keys SHALL be imported again

#### Scenario: Settings ignored afterwards

- **WHEN** the OpenAI key in the deployment settings differs from the user's stored key
- **THEN** the user's AI runs SHALL use the stored key

### Requirement: Mocked brokerage per user

When the deployment uses the mocked brokerage, every user SHALL count as having Alpaca keys and
SHALL get their own mocked account, separate from every other user's. No Alpaca keys SHALL be
asked for or stored.

#### Scenario: Two users on DEV

- **WHEN** two users trade on a deployment with the mocked brokerage
- **THEN** each user SHALL see only the positions and orders of their own mocked account
