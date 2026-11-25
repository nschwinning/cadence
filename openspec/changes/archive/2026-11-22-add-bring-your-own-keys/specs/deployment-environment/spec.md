## ADDED Requirements

### Requirement: Account mode per user

The configured account mode and `ALPACA_ALLOW_LIVE` SHALL stay deployment-wide. The verified
account mode, the mismatch, and whether trading is enabled SHALL be determined per brokerage
account from that account's keys:

- the environment report and the header badge SHALL describe the signed-in user's own account;
- the trading guard SHALL check the account an order is placed on.

A user without Alpaca keys SHALL be reported with verified mode `unknown` and trading disabled
for the reason "missing Alpaca keys". With the mocked brokerage, every user's account SHALL be
`mock`.

#### Scenario: One user's live keys do not block another

- **WHEN** Bob's stored keys verify as live on a paper deployment, and Alice's verify as paper
- **THEN** Bob's orders SHALL be refused with the mismatch reason, Alice's orders SHALL be
  submitted, and each user's badge SHALL show their own state

#### Scenario: User without keys

- **WHEN** a user without Alpaca keys loads the application
- **THEN** the environment report SHALL show verified mode `unknown` and trading disabled with
  the reason "missing Alpaca keys"
