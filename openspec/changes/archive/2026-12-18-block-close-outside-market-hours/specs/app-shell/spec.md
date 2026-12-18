## ADDED Requirements

### Requirement: Close portfolio control respects market hours

On an AI portfolio's detail page, the "Close portfolio" control SHALL be disabled when the session's close readiness reports that a close is not currently allowed, that is, when the equity market is closed and the portfolio holds equities. While disabled, it SHALL show a hint explaining why: "Market closed — this portfolio holds stocks; close it during market hours".

The control SHALL stay enabled in these cases, because the server still enforces the rule:
- while the readiness read is loading;
- when the readiness read fails.

The readiness SHALL be refreshed periodically while the page is open, so the control re-enables once the market opens without a manual reload.

When a close request is refused with a conflict, the page SHALL show the server's message rather than a generic one.

The close request SHALL use its own client timeout, long enough to cover the server's worst-case close. That worst case includes the server's wait for sell fills, so the page never reports a close as failed while the server is still completing it. Every other request SHALL keep the application's shared default timeout.

#### Scenario: Close disabled outside market hours for an equity portfolio

- **WHEN** the user opens the detail page of an active AI portfolio that holds equities while the equity market is closed
- **THEN** the "Close portfolio" control SHALL be disabled and the market-closed hint SHALL be shown

#### Scenario: Close enabled for a crypto-only portfolio outside market hours

- **WHEN** the user opens the detail page of an active AI portfolio that holds only crypto while the equity market is closed
- **THEN** the "Close portfolio" control SHALL be enabled and no market-closed hint SHALL be shown

#### Scenario: Close enabled while readiness is unknown

- **WHEN** the close-readiness read is still loading or has failed
- **THEN** the "Close portfolio" control SHALL remain enabled for an active portfolio

#### Scenario: Server refusal is shown readably

- **WHEN** a close request is refused with a conflict carrying a message
- **THEN** the page SHALL display that message

#### Scenario: Close request outlasts the shared timeout

- **WHEN** the user confirms a close
- **THEN** the request SHALL use the close-specific timeout, which exceeds the server's sell-fill wait, rather than the shared default
