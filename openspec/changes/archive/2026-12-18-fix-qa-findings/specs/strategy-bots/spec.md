## ADDED Requirements

### Requirement: Exit blocked by an account shortfall

When a strategy bot tries to exit a position (for a signal, take-profit, stop-loss, drawdown kill-switch, or stop flatten) and the long-only sell guard refuses the sell because the brokerage account holds less of the symbol than the position's quantity, the system SHALL mark the position **exit blocked**, recording when it was first blocked, and SHALL keep the position open. While a position is exit blocked, each later tick that would exit it SHALL first check the account's held quantity and, while that quantity is still short of the position's quantity, SHALL NOT submit a sell and SHALL NOT journal another refused order intent for it. Once the account holds at least the position's quantity, the next tick that would exit the position SHALL submit the exit normally and SHALL clear the exit-blocked mark. Only the first refusal of a blocked spell SHALL be journaled. An exit-blocked position SHALL NOT receive new entries. The exit-blocked mark (its timestamp, or none) SHALL be returned with the bot's open positions, and the bot detail view SHALL show an **Exit blocked** badge on such a position together with a hint that the account holds less than the bot's position and the shortfall can be resolved on the Account page.

#### Scenario: A refused exit flags the position

- **WHEN** a bot's signal exit for 10 shares of UNP is refused because the account holds 4 shares of UNP
- **THEN** the position SHALL stay open, be marked exit blocked with the time of the refusal, and exactly one refused order intent SHALL be journaled

#### Scenario: A blocked exit is not retried while the shortfall persists

- **WHEN** later ticks would exit that exit-blocked position while the account still holds fewer than 10 shares of UNP
- **THEN** the system SHALL NOT submit a sell and SHALL NOT journal any further order intent for it

#### Scenario: The exit resumes once the account covers the position

- **WHEN** the account's UNP holding reaches at least 10 shares and a tick would exit the exit-blocked position
- **THEN** the system SHALL submit the exit sell normally and clear the exit-blocked mark

#### Scenario: The bot detail shows the blocked exit

- **WHEN** a user opens the detail view of a bot with an exit-blocked position
- **THEN** that position SHALL show an "Exit blocked" badge with a hint to resolve the shortfall on the Account page, and positions that are not blocked SHALL show no badge
