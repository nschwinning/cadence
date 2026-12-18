## ADDED Requirements

### Requirement: Churn control is a per-session opt-in

The system SHALL let a client opt an AI portfolio into churn control when building it. The build request SHALL accept an opt-in flag and three values:
- **Minimum trade size:** in US dollars, default 100.
- **Drift band:** a weight fraction, default 0.02, meaning 2 percentage points.
- **Minimum holding period:** in whole days, default 5.

An omitted flag SHALL mean opted out, and an omitted value SHALL take its default. A value of 0 SHALL disable that individual rule. The system SHALL reject these values:
- a minimum trade size below 0 or above 1,000,000;
- a drift band below 0 or above 0.5;
- a minimum holding period below 0 or above 365 days, or one that is not a whole number.

The opt-in and the three values SHALL be persisted on the session. They SHALL be returned with the session's read data. They SHALL be frozen into the build's request payload like the other build options. A session built before this capability existed SHALL be treated as opted out, with the default values.

#### Scenario: Build opted in with defaults

- **WHEN** a client builds an AI portfolio with churn control enabled and no values
- **THEN** the session SHALL be persisted opted in with a minimum trade size of 100, a drift band of 0.02 and a minimum holding period of 5 days

#### Scenario: Build without the flag

- **WHEN** a client builds an AI portfolio without the churn-control flag
- **THEN** the session SHALL be persisted opted out

#### Scenario: Invalid value rejected

- **WHEN** a client builds an AI portfolio with a drift band of 0.8
- **THEN** the system SHALL reject the request as invalid and create no session

#### Scenario: Pre-existing session

- **WHEN** a session built before churn control existed is read
- **THEN** it SHALL report churn control off with the default values

### Requirement: Change a session's churn-control settings

The system SHALL let a client who may act on a session switch its churn-control opt-in on or off and change its three values at any time, using the same validation as the build. The change SHALL take effect from the session's next rebalance. It SHALL NOT alter the session's recorded trades, positions or value snapshots. A request for an unknown session SHALL fail as not found. A request with an out-of-range value SHALL be rejected and leave the settings unchanged.

#### Scenario: Turn churn control on for an existing session

- **WHEN** a client enables churn control on an opted-out session with a minimum trade size of 250
- **THEN** the session SHALL be persisted opted in with that value, and its next rebalance SHALL apply the rules

#### Scenario: Turn churn control off

- **WHEN** a client disables churn control on an opted-in session
- **THEN** the session's next rebalance SHALL trade exactly as a session that never opted in

#### Scenario: Unknown session

- **WHEN** a client changes churn control for a session id that does not exist
- **THEN** the system SHALL respond with a not-found error

#### Scenario: Out-of-range value

- **WHEN** a client sets a minimum holding period of -1
- **THEN** the system SHALL reject the request and leave the session's churn-control settings unchanged

### Requirement: Rebalance applies churn control to opted-in sessions

For a session opted into churn control, after the rebalance has sized every ticker into a planned order, the system SHALL hold back planned orders according to the rules below. Holding back means placing no order for that ticker this run. The checks SHALL be evaluated in this order, and the first rule that matches SHALL be the recorded reason:

1. **Minimum holding period:** a planned sell, whether a trim or a full exit, of a position opened fewer than the configured number of days before the run SHALL be held back. A position whose opening time is unknown SHALL NOT be held back by this rule.
2. **Drift band:** a planned buy or sell for a ticker the session already holds and that keeps a non-zero target weight SHALL be held back when the absolute difference between the position's current weight and its target weight is smaller than the drift band. Current weight is the position's value at the run's reference price divided by the sizing base. This rule does not apply to:
   - a new entry, meaning a ticker not currently held;
   - a full exit, meaning a held ticker whose target weight is zero;
   - a trim that brings a position down to the session's per-asset guardrail cap when the session opted into the risk guardrails.
3. **Minimum trade size:** a planned buy or sell whose notional is below the minimum trade size SHALL be held back, except a full exit of a held ticker whose target weight is zero.

A rule configured as 0 SHALL never hold back an order. When the session is not opted in, no rule SHALL apply, and the rebalance SHALL plan and place exactly the orders it would without this capability.

Churn control SHALL apply to the weekday rebalance, the crypto-only rebalance and the opening allocation. It SHALL NOT apply to stop-loss exits, closing a session, or liquidations caused by changing a session's asset scope.

When churn control holds back at least one planned sell, the system SHALL cap the remaining planned buys. Their total notional SHALL NOT exceed the session's free cash above the reserved cash buffer plus the notional of the sells still being placed. The system SHALL scale the buys down proportionally to fit, re-size each one to its tradable quantity, and drop any buy that falls below its minimum tradable amount or the minimum trade size. A dropped buy SHALL be recorded as held back for the cash cap.

#### Scenario: Recently opened position is not sold

- **WHEN** an opted-in session with a 5-day minimum holding period holds a position opened 2 days ago, and the AI drops it from the targets
- **THEN** the system SHALL place no sell for it this run and SHALL record it as held by the minimum holding period

#### Scenario: Small drift is not traded

- **WHEN** an opted-in session with a 0.02 drift band holds a position at 11.2% weight whose target weight is 10%
- **THEN** the system SHALL place no order for it this run

#### Scenario: Drift beyond the band is traded

- **WHEN** an opted-in session with a 0.02 drift band holds a position at 14% weight whose target weight is 10%
- **THEN** the system SHALL place the trim toward the target, subject to the other rules

#### Scenario: Small order is skipped but a full exit is not

- **WHEN** an opted-in session with a $100 minimum trade size plans a $40 buy for a new entry and a $60 full exit of a position dropped from the targets and opened more than the holding period ago
- **THEN** the system SHALL hold back the $40 buy and SHALL place the $60 exit

#### Scenario: Stop-loss is unaffected

- **WHEN** an opted-in session's position opened yesterday breaches its stop-loss
- **THEN** the stop-loss exit SHALL be placed regardless of the minimum holding period

#### Scenario: Held sell cannot fund buys

- **WHEN** churn control holds back a planned $2,000 sell, and the planned buys totalling $2,500 would have been funded by that sell plus $500 of free cash above the buffer
- **THEN** the system SHALL scale the buys down so they total no more than $500

#### Scenario: Not opted in

- **WHEN** a session that is not opted into churn control is rebalanced
- **THEN** the system SHALL place every planned order exactly as it would without churn control

### Requirement: Record orders held back by churn control

The system SHALL record every order churn control held back on the rebalance run, with:
- the ticker;
- the side;
- the rule that held it back (minimum holding period, drift band, minimum trade size, or cash cap);
- the notional the order would have had.

The record SHALL be exposed with the run's details in the AI run read data. Held-back orders SHALL NOT count as executed or not-executed orders. A run whose placed orders all executed SHALL keep a succeeded status even when churn control held some orders back. A run with no held-back orders, or whose session is not opted in, SHALL expose an empty or absent record.

#### Scenario: Holds exposed on the run

- **WHEN** a rebalance run held back a drift-band trim of AAPL and a minimum-trade-size buy of MSFT
- **THEN** reading that run SHALL return both, each with its ticker, side, rule and notional

#### Scenario: Holds do not make a run partial

- **WHEN** every order a rebalance placed executed and churn control held back two others
- **THEN** the run's status SHALL be succeeded
