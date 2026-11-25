## ADDED Requirements

### Requirement: Key status per user

The status report SHALL describe the broker, web-search and AI model backends as configured for
the signed-in user's own key set: configured means the user has the key. Reachability SHALL be
probed with the user's keys, and only for keys that are set. For admins, the report SHALL also
include the same entries for the platform key set, labelled as platform. Market data and the
model gateway SHALL remain deployment-wide. No key value SHALL be included.

#### Scenario: User without an AI key

- **WHEN** a user without OpenAI or Anthropic keys requests the system status
- **THEN** the AI model backend SHALL be reported as not configured and SHALL NOT be probed

#### Scenario: Admin sees platform keys

- **WHEN** an admin requests the system status
- **THEN** the report SHALL include entries for the platform key set in addition to the admin's
  own
