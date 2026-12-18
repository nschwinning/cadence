## ADDED Requirements

### Requirement: AI build form hides the asset-class cap for a single-class scope

While the AI portfolio build form's asset scope is stocks only or crypto only, the form SHALL NOT show the **maximum percentage per asset class** guardrail control, SHALL NOT validate it, and SHALL send no per-class cap with the build request, even when the guardrails are enabled. While the scope is both, the control SHALL be shown, validated, and sent as before. Switching the scope back to both SHALL show the control again with its previous (or default) value.

#### Scenario: Stocks-only scope hides the class cap

- **WHEN** a user selects the stocks-only scope and enables the risk guardrails in the build form
- **THEN** the form SHALL NOT show the maximum-per-asset-class control, and submitting SHALL send no per-class cap while sending the other guardrail parameters

#### Scenario: Both scope shows the class cap

- **WHEN** a user selects the both scope and enables the risk guardrails in the build form
- **THEN** the form SHALL show the maximum-per-asset-class control and send its value with the build request

### Requirement: Session detail marks the asset-class cap as not applicable

When a session's risk guardrails are enabled, the session detail view SHALL show the maximum percentage per asset class as **not applicable** whenever the session's current asset scope is stocks only or crypto only, whatever value the session has persisted, because that cap is not enforced for a single-class scope. When the scope is both, the view SHALL show the persisted cap, or that no per-class cap is set when none is persisted.

#### Scenario: Stocks-only session shows the class cap as not applicable

- **WHEN** a user opens the detail view of a stocks-only session with guardrails enabled and a persisted maximum per asset class of 60%
- **THEN** the view SHALL show the maximum per asset class as not applicable rather than 60%

#### Scenario: Two-class session shows its class cap

- **WHEN** a user opens the detail view of a session whose scope is both, with guardrails enabled and a maximum per asset class of 60%
- **THEN** the view SHALL show the maximum per asset class as 60%
