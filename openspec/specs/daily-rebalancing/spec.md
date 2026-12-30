# daily-rebalancing Specification

## Purpose
Keeps AI-managed paper portfolios current by letting the AI re-evaluate holdings and place adjusting trades once per trading day, triggered automatically by a scheduled job, so a portfolio drifts with the AI's evolving view rather than being set once and forgotten.

## Requirements

### Requirement: Rebalance a session

The system SHALL rebalance a single active AI-managed session (rules-based portfolios follow "Scheduled rules-based rebalance" instead): read its current live positions and account summary, assemble candidate tickers from the current asset universe **restricted to the session's persisted asset scope** (stocks only, crypto only, or both — enriched with name, sector, category, and eligibility), and ask the AI — **using the session's persisted risk profile** (conservative, balanced, or aggressive), defaulting to balanced when none is persisted — to produce a set of long-only target allocations — fractions in [0, 1] — together with a **declared cash fraction** in [0, 1], the allocations and the declared cash fraction together summing to approximately 1.0, for the whole portfolio (see "Declared cash in the rebalance target"). Cash-like pseudo-tickers SHALL never be presented as candidates or traded as targets (see "Cash pseudo-tickers are never traded by AI portfolios"). The assembled candidate universe SHALL be the session's `universe`-membership assets only, **except when the session opted into watchlist inclusion** (the opt-in frozen at build time; a session with no persisted opt-in SHALL be treated as opted out), in which case the candidate universe SHALL be the **union of `universe`-membership and `watchlist`-membership assets**; watchlist-membership assets admitted this way SHALL still be restricted to the session's asset scope and SHALL remain subject to every candidate gate below (stop-loss quarantine, the trend gate when opted in, eligibility, and the unexecutable-ticker exclusion), with no relaxation. Candidate tickers the session does not currently hold that are **currently quarantined for the session by a recent stop-loss** (their cooldown has not yet expired) SHALL be excluded from the candidate set presented to the AI, regardless of the trend opt-in, so that a just-stopped position is not immediately re-entered; a quarantine whose cooldown has expired SHALL no longer exclude its ticker; a ticker the session still holds SHALL NOT be excluded by a quarantine. The technical-indicator trend strategy SHALL be applied to the rebalance **only when the session opted into it** (the opt-in frozen at build time; a session with no persisted opt-in SHALL be treated as opted out). **When the session opted in**: candidate tickers the session does not currently hold SHALL be **hard-filtered by the deterministic trend gate** derived from each asset's latest stored technical-indicator snapshot — a candidate whose uptrend gate does not pass SHALL be dropped from the candidate set and SHALL NOT be presented to the AI, so that new positions are only ever entered in confirmed uptrends; a candidate that has no stored indicator snapshot (its trend cannot be established) SHALL be treated as failing the gate and dropped; the candidates that survive the gate SHALL be annotated with their trend indicators; and for each ticker the session currently holds, the system SHALL attach the holding's full indicator set and deterministic reversal flags to the AI's input and let the **AI decide** whether to sell, trim, or hold; holdings SHALL NOT be hard-exited by the trend gate. **When the session did not opt in**: no trend gate SHALL be applied — every in-scope candidate the session does not hold SHALL be presented to the AI without indicator annotations, and holdings SHALL NOT carry indicator or reversal context. **When the session opted into the risk guardrails** (the opt-in and parameters frozen at build time; a session with no persisted guardrail setting SHALL be treated as opted out), the AI SHALL be told the guardrail caps (maximum per asset, maximum per asset class, minimum number of positions, and maximum invested percentage) so it can plan within them — the maximum per asset class only when the session's asset scope is both (see "Asset-class cap applies only to a two-class scope"). The AI MAY research and propose assets not currently in the universe (discovery is always enabled), which SHALL be added to the universe on a best-effort basis bounded by a configured maximum number of new assets per run; **a discovered asset whose category falls outside the session's asset scope SHALL be rejected — not added and not traded**, and — **only when the session opted into the trend strategy** — a discovered asset that does not pass the trend gate SHALL likewise be excluded from the candidate set presented to the AI. When a session has no persisted asset scope (for example a session built before this capability existed), the rebalance SHALL treat its scope as both. **When the session opted into the risk guardrails, the system SHALL deterministically enforce them on the AI's target-allocation vector before computing target share counts** so that no single ticker exceeds the maximum-per-asset cap, no asset class exceeds the maximum-per-class cap (applied only when the session's asset scope is both), and the total invested fraction does not exceed the maximum invested percentage (the remainder held as cash) — excess weight removed by a per-asset or per-class cap SHALL be redistributed proportionally to the tickers still below their caps, and when the caps cannot absorb the full capital the shortfall SHALL remain as cash; the deterministic enforcement is the guarantee and the caps given to the AI are advisory. The minimum-number-of-positions guardrail SHALL NOT be enforced by fabricating holdings the AI did not target: it is applied as the AI instruction above plus the diversification floor implied by the maximum-per-asset cap, and when the AI targets fewer holdings than the configured minimum the shortfall SHALL be recorded as a guardrail observation on the run rather than failing the rebalance. The system SHALL then re-weight the portfolio toward those (guardrail-enforced) targets: for each ticker it SHALL compare the currently held share count with the target share count implied by the allocation and the allocated capital, and apply the difference as a brokerage order — buying to increase a position, selling to reduce it, and fully selling any held position that is absent from the targets or given an allocation of ~0. Trivial fractional differences (less than one whole share) SHALL be skipped. The AI's research SHALL be cost-bounded per run by a configured maximum number of reasoning turns and a hard cap on the number of web searches. The rebalance SHALL be processed in the background and recorded as an AI-portfolio event and a session run.

#### Scenario: Rebalance applies AI decisions

- **WHEN** a rebalance runs for an active session
- **THEN** the system SHALL trade toward the AI's target allocations — buying under-weight holdings, selling over-weight holdings, and fully exiting holdings absent from the targets — record the trades and closed positions, update the portfolio's holdings to the resulting target set, and mark the event succeeded

#### Scenario: Rebalance honours the session's asset scope

- **WHEN** a rebalance runs for a session whose asset scope is stocks only (or crypto only)
- **THEN** the AI SHALL be given only universe assets whose category matches the scope, and any AI-discovered asset outside that scope SHALL be rejected rather than added or traded

#### Scenario: Watchlist assets are candidates only when the session opted in

- **WHEN** a rebalance runs for a session that opted into watchlist inclusion and the universe contains watchlist-membership assets within the session's asset scope
- **THEN** the candidate set presented to the AI SHALL include those watchlist-membership assets alongside the universe-membership assets, each still subject to the session's asset scope and to the quarantine, trend, eligibility, and unexecutable-ticker gates

#### Scenario: Watchlist assets excluded when the session did not opt in

- **WHEN** a rebalance runs for a session that did not opt into watchlist inclusion (including a session built before the option existed) and the universe contains watchlist-membership assets
- **THEN** the candidate set presented to the AI SHALL contain only universe-membership assets, excluding the watchlist-membership assets, exactly as today

#### Scenario: Watchlist candidates still honour the session's asset scope

- **WHEN** a rebalance runs for a session that opted into watchlist inclusion with a stocks-only (or crypto-only) asset scope and a watchlist-membership asset falls outside that scope
- **THEN** the system SHALL exclude that out-of-scope watchlist asset from the candidate set, applying the asset scope to watchlist assets exactly as it does to universe assets

#### Scenario: Rebalance applies the session's risk profile

- **WHEN** a rebalance runs for a session that was built with a non-default risk profile (for example aggressive or conservative)
- **THEN** the AI SHALL be asked to rebalance toward that persisted risk profile rather than a fixed default, and a session built before this behaviour existed (no persisted risk profile) SHALL be treated as balanced

#### Scenario: Rebalance enforces the session's frozen guardrails

- **WHEN** a rebalance runs for a session that was built with the risk guardrails enabled and the AI returns target allocations that exceed the maximum-per-asset cap, exceed the maximum-per-class cap, or would invest more than the maximum invested percentage
- **THEN** the system SHALL clamp and redistribute the target weights so no ticker exceeds the per-asset cap and no class exceeds the per-class cap, SHALL scale them so the invested fraction does not exceed the maximum invested percentage (holding the remainder as cash), and SHALL compute target share counts from the enforced weights

#### Scenario: Rebalance ignores guardrails when opted out

- **WHEN** a rebalance runs for a session that was not built with the risk guardrails (including a session built before the guardrails existed)
- **THEN** the system SHALL apply no allocation caps and SHALL trade toward the AI's target allocations unchanged by any guardrail

#### Scenario: Recently stopped tickers are excluded during cooldown

- **WHEN** a rebalance runs for a session that has a stop-loss quarantine whose cooldown has not yet expired, and the quarantined ticker is a candidate the session does not currently hold
- **THEN** the system SHALL exclude that ticker from the candidate set presented to the AI, so the AI cannot immediately re-buy the just-stopped position

#### Scenario: Expired quarantine no longer excludes a ticker

- **WHEN** a rebalance runs for a session whose stop-loss quarantine for a ticker has passed its cooldown expiry
- **THEN** the system SHALL present that ticker as an ordinary candidate again (subject to the usual scope and trend rules)

#### Scenario: Candidates are hard-filtered by the trend gate

- **WHEN** a rebalance runs for a session that opted into the technical-indicator trend strategy and assembles candidate tickers the session does not currently hold
- **THEN** the system SHALL drop every candidate whose latest indicator snapshot does not pass the uptrend gate (including candidates with no stored snapshot) and SHALL present only the surviving, trend-confirmed candidates — annotated with their trend indicators — to the AI

#### Scenario: Holdings carry trend context for AI-decided exits

- **WHEN** a rebalance runs for a session that opted in and assembles the session's current holdings
- **THEN** the system SHALL attach each holding's full indicator set and deterministic reversal flags to the AI's input and SHALL let the AI decide whether to sell, trim, or hold that position, without hard-exiting any holding on the trend gate

#### Scenario: Rebalance ignores technical indicators when opted out

- **WHEN** a rebalance runs for a session that did not opt into the trend strategy
- **THEN** the system SHALL NOT apply the trend gate to candidates and SHALL NOT attach indicator or reversal context to candidates or holdings, presenting every in-scope candidate the session does not hold to the AI without indicator annotations

#### Scenario: Session not eligible

- **WHEN** a rebalance is requested for a session that is neither an active AI-managed session nor an active rules-based portfolio
- **THEN** the system SHALL reject the request

#### Scenario: A rebalance is already running for the session

- **WHEN** a rebalance is requested while one is already running for that session
- **THEN** the system SHALL skip starting a second concurrent rebalance for that session

### Requirement: Enrollment in daily rebalancing

The system SHALL record, per session, its rebalance **cadence** — daily, weekly, or monthly — as its scheduling mode. A session is **enrolled** when it carries any of these three rebalancing cadences, and only enrolled, active sessions SHALL be picked up by the trigger. Every session created by an AI portfolio build SHALL be enrolled with the cadence chosen at build, defaulting to daily when none is chosen; the build SHALL NOT offer a way to disable rebalancing entirely. (The non-enrolled, manual scheduling mode remains a valid recorded state for sessions created by other means or before enrollment was mandatory.) A session with no persisted cadence (for example one built before this option existed) SHALL be treated as daily.

#### Scenario: Build enrolls a session

- **WHEN** an AI portfolio is built
- **THEN** the resulting session SHALL be enrolled for rebalancing, regardless of any client input, because the build offers no way to disable rebalancing

#### Scenario: Build freezes the chosen cadence

- **WHEN** an AI portfolio is built selecting weekly (or monthly) rebalancing
- **THEN** the resulting session SHALL be recorded with that cadence and every later automated rebalance for the session SHALL follow it

#### Scenario: Build defaults to daily cadence

- **WHEN** an AI portfolio is built without specifying a cadence
- **THEN** the resulting session SHALL be enrolled with daily rebalancing

### Requirement: Cron-guarded daily rebalance trigger

The system SHALL expose an endpoint that triggers a rebalance for every active session enrolled in **any** rebalancing cadence (daily, weekly, or monthly). For each such session the endpoint SHALL apply a per-session **calendar-boundary due-check** before starting its rebalance: a **daily** session is always due; a **weekly** session is due only on the first trigger run of a new ISO week (year, week), evaluated in the US market timezone (Eastern); a **monthly** session is due only on the first trigger run of a new calendar month (year, month), evaluated in the US market timezone (Eastern); and a session that has **never completed a rebalance** (never allocated) is due now regardless of cadence, so its opening allocation is not delayed by its cadence. The endpoint SHALL be protected by a shared-secret token supplied in a request header; a missing or incorrect token SHALL be rejected, and when the configured token is empty every request SHALL be rejected. The endpoint SHALL start the per-session rebalances in the background, skip sessions that already have a rebalance running, **skip sessions that are not yet ready for daily rebalancing because their initial build orders have not all filled (see "Defer a session until its build orders have filled")**, skip sessions whose cadence is **not yet due**, and return immediately with which sessions were triggered and which were skipped. **A session skipped because its build orders have not yet filled SHALL be reported as skipped, distinctly from a session skipped because a rebalance is already running, so its deferral is observable; such a session SHALL be picked up by a later trigger once its build orders have filled.** A session skipped only because it is **not yet due** SHALL be reported with a reason distinct from "already running" and "awaiting build fill", and SHALL be picked up on a later trigger once its period boundary is crossed.

#### Scenario: Valid token triggers all enrolled sessions

- **WHEN** the endpoint is called with the correct token
- **THEN** the system SHALL start a rebalance for each active enrolled session that is ready and due (skipping any already running, any whose build orders have not yet filled, and any not yet due) and respond with the triggered and skipped session ids

#### Scenario: Invalid or missing token

- **WHEN** the endpoint is called without a token or with an incorrect token, or the configured token is empty
- **THEN** the system SHALL reject the request and SHALL NOT start any rebalance

#### Scenario: Freshly-built session with unfilled build orders is skipped

- **WHEN** the endpoint is called and an active enrolled session's initial build orders have not all reached a terminal filled state
- **THEN** the system SHALL NOT start a rebalance for that session and SHALL report it among the skipped sessions

#### Scenario: Session included once its build orders fill

- **WHEN** the endpoint is called and an active enrolled session's initial build orders have all reached a terminal filled state
- **THEN** the system SHALL start a rebalance for that session (unless one is already running)

#### Scenario: Daily session is always due

- **WHEN** the endpoint is called and an active daily-cadence session is ready
- **THEN** the system SHALL start a rebalance for that session on every trigger run

#### Scenario: Weekly session rebalances once per ISO week

- **WHEN** the endpoint is called and an active weekly-cadence session has already completed a rebalance earlier in the current ISO week
- **THEN** the system SHALL skip that session as not yet due; **AND WHEN** the endpoint is called on the first trigger run of the next ISO week, the system SHALL start a rebalance for that session

#### Scenario: Monthly session rebalances once per calendar month

- **WHEN** the endpoint is called and an active monthly-cadence session has already completed a rebalance earlier in the current calendar month
- **THEN** the system SHALL skip that session as not yet due; **AND WHEN** the endpoint is called on the first trigger run of the next calendar month, the system SHALL start a rebalance for that session

#### Scenario: Never-allocated session is due regardless of cadence

- **WHEN** the endpoint is called and an active weekly- or monthly-cadence session has never been allocated (has no completed rebalance)
- **THEN** the system SHALL treat the session as due and start its opening allocation on the next trigger run rather than waiting for a period boundary

#### Scenario: Not-yet-due session reported distinctly

- **WHEN** the endpoint skips a session only because its cadence is not yet due
- **THEN** the system SHALL report it under a skip reason separate from "already running" and "awaiting build fill"

### Requirement: Defer a session until its build orders have filled

The system SHALL treat a freshly-built AI-managed session as **not yet ready for daily rebalancing** until the broker orders placed by its initial build have all reached a terminal filled/settled state, and SHALL treat it as ready once they have. Readiness SHALL be determined from the **actual broker fill status** of the session's initial build orders — not from an elapsed-run count, a wall-clock delay, or the optimistic local ledger. Before deciding readiness the system SHALL refresh those build orders' statuses against the broker (reconciling their recorded status with the broker's current order state), because the separate order-reconciliation trigger is not guaranteed to have run first. A session whose initial build placed **no orders that need to settle** — an all-cash build, or a build whose orders have already reached a terminal filled state (for example under an immediate-fill broker) — SHALL be considered ready immediately, so that this readiness gate never permanently strands a session. A build order that reached a terminal non-filled state (for example cancelled or rejected) SHALL NOT keep the session deferred, since it will never fill. This readiness gate governs only the automatic daily rebalance trigger; it SHALL NOT block a manually-requested single-session rebalance.

#### Scenario: Build orders still unfilled

- **WHEN** readiness is evaluated for a session whose initial build orders are still in a non-terminal state (for example placed while the market was closed and still submitted/pending at the broker)
- **THEN** the system SHALL report the session as not yet ready for daily rebalancing

#### Scenario: Build orders have filled

- **WHEN** readiness is evaluated for a session whose initial build orders have all reached a terminal filled state (confirmed against the broker)
- **THEN** the system SHALL report the session as ready for daily rebalancing

#### Scenario: No build orders to wait on

- **WHEN** readiness is evaluated for a session whose initial build placed no orders that need to settle (an all-cash build, or one whose orders already filled — for example under an immediate-fill broker)
- **THEN** the system SHALL report the session as ready immediately

#### Scenario: Terminal non-filled build order does not strand the session

- **WHEN** readiness is evaluated for a session whose initial build orders have all reached a terminal state, some filled and any remainder cancelled or rejected
- **THEN** the system SHALL NOT keep the session deferred on account of the non-filled orders and SHALL report it as ready

#### Scenario: Manual rebalance is not deferred

- **WHEN** a rebalance is requested manually for a session whose initial build orders have not yet filled
- **THEN** the readiness gate SHALL NOT block the manual rebalance

### Requirement: Execution guarded by market status

The system SHALL only place rebalance orders when the market is open, so that market orders are not sent into a closed market.

#### Scenario: Market closed

- **WHEN** a scheduled rebalance fires while the market is closed
- **THEN** the system SHALL not place orders and SHALL record the run as skipped

### Requirement: Notify on daily rebalance outcomes

The system SHALL send a push notification reporting the outcome of a daily (cron-triggered) rebalance for a session. A notification SHALL be sent when a daily rebalance submits one or more orders, summarizing at least the portfolio, the number of orders submitted, and each submitted order's side (buy/sell) and ticker. A notification SHALL also be sent when a daily rebalance fails, including a brief failure reason. The system SHALL NOT send a notification when a daily rebalance is skipped (for example the market is closed and nothing is tradable) or completes without submitting any order. Manually-triggered rebalances SHALL NOT send notifications. Notification delivery SHALL be best-effort: a failure to send a notification SHALL be logged and SHALL NOT change the rebalance outcome or the recorded event or run. When push-notification credentials are not configured, notifications SHALL be silently disabled and the rebalance SHALL proceed normally.

#### Scenario: Orders submitted by the daily job

- **WHEN** a daily rebalance submits one or more orders for a session
- **THEN** the system SHALL send a push notification summarizing the portfolio, the number of orders, and each order's side and ticker

#### Scenario: Daily job fails

- **WHEN** a daily rebalance run fails with an error
- **THEN** the system SHALL send a push notification including a brief failure reason

#### Scenario: Daily job skips or submits no orders

- **WHEN** a daily rebalance is skipped (market closed with nothing tradable) or completes without submitting any order
- **THEN** the system SHALL NOT send a notification

#### Scenario: Manual rebalance is not notified

- **WHEN** a rebalance is triggered manually (not by the daily cron job)
- **THEN** the system SHALL NOT send a notification, regardless of orders submitted or failure

#### Scenario: Notification delivery fails

- **WHEN** sending a notification fails (transport error or non-configured credentials)
- **THEN** the system SHALL log the condition and SHALL complete the rebalance and record its event and run exactly as if notification had not been attempted

### Requirement: Cron-guarded weekend crypto-only rebalance trigger

The system SHALL expose an endpoint, separate from the daily rebalance trigger, that
starts a **crypto-only** rebalance for every active **daily-cadence** session enrolled
in rebalancing. Weekly- and monthly-cadence sessions SHALL NOT be tended by this
weekend crypto trigger, so a mixed stock+crypto weekly- or monthly-cadence session is
rebalanced as a whole exactly once per period on a weekday run rather than having its
crypto sleeve rebalanced separately on the weekend. The endpoint SHALL be protected by
the same shared-secret token as the
daily trigger supplied in a request header; a missing or incorrect token SHALL be
rejected, and when the configured token is empty every request SHALL be rejected. The
endpoint SHALL start the per-session crypto-only rebalances in the background, skip
sessions that already have a rebalance running, skip sessions that are not yet ready
because their initial build orders have not all filled (see "Defer a session until
its build orders have filled"), and **skip, without invoking the agent, any session
that neither holds nor targets any crypto**. It SHALL return immediately with which
sessions were triggered and which were skipped, distinguishing the skip reasons
(already running, awaiting build fill, or no crypto to rebalance).

This trigger is intended to be scheduled on days the weekday daily trigger does not
run (weekends), so that crypto — which trades around the clock — is still rebalanced
on those days while equities are left untouched. The scheduling cadence itself is a
deployment concern (the cron schedule), not enforced by this endpoint; the endpoint
SHALL perform a crypto-only rebalance whenever it is validly called.

#### Scenario: Valid token triggers crypto-only rebalances

- **WHEN** the endpoint is called with the correct token
- **THEN** the system SHALL start a crypto-only rebalance for each active
  daily-cadence session that is ready and involves crypto, and respond with the
  triggered and skipped session ids

#### Scenario: Invalid or missing token

- **WHEN** the endpoint is called without a token or with an incorrect token, or the
  configured token is empty
- **THEN** the system SHALL reject the request and SHALL NOT start any rebalance

#### Scenario: Session with no crypto is skipped without the agent

- **WHEN** the endpoint is called and an active enrolled session neither holds nor
  targets any crypto asset
- **THEN** the system SHALL NOT start a rebalance for that session, SHALL NOT invoke
  the AI agent for it, and SHALL report it among the skipped sessions with a reason
  distinguishing it from sessions skipped for already running or awaiting build fill

#### Scenario: Freshly-built session with unfilled build orders is skipped

- **WHEN** the endpoint is called and an active enrolled session's initial build
  orders have not all reached a terminal filled state
- **THEN** the system SHALL NOT start a rebalance for that session and SHALL report it
  among the skipped sessions

#### Scenario: Already-running session is skipped

- **WHEN** the endpoint is called and a session already has a rebalance running
- **THEN** the system SHALL NOT start a second rebalance for that session and SHALL
  report it as skipped for already running

#### Scenario: Weekly or monthly session is not tended on the weekend

- **WHEN** the endpoint is called and an active session's cadence is weekly or monthly
- **THEN** the system SHALL NOT start a crypto-only rebalance for that session

### Requirement: Declared cash in the rebalance target

The rebalance AI SHALL be able to declare, alongside its target allocations, the fraction of the portfolio it wants held as cash (a value in [0, 1], treated as 0 when not given). Every rebalance prompt — whatever prompt version the session has frozen, including the crypto-only prompt — SHALL tell the AI that it can hold cash by declaring this fraction, that the target allocations and the declared cash fraction together sum to approximately 1.0, and that cash SHALL NOT be expressed as a ticker. Before sizing, the system SHALL scale the positive target allocations so that together they fill `1 − declared cash fraction` of the sizing base; a declared cash fraction of 0 SHALL reproduce the previous fully invested behaviour. When the declared cash fraction is 1 (or there are no positive targets) the target invested fraction SHALL be 0 and every holding SHALL be sold. When the session opted into the risk guardrails, the guardrails SHALL be enforced as before and the resulting invested fraction SHALL be the smaller of `1 − declared cash fraction` and the maximum invested percentage. The cash buffer reserve, unexecutable-weight redeployment, and the crypto-only budget SHALL apply to the scaled targets unchanged. The declared cash fraction SHALL be recorded with the run's AI output.

#### Scenario: AI declares cash

- **WHEN** a rebalance's AI returns targets A 0.5 and B 0.3 with a declared cash fraction of 0.2 for a session without guardrails
- **THEN** the system SHALL size A at 50% and B at 30% of the sizing base and hold the remaining 20% as cash

#### Scenario: No declared cash keeps the portfolio fully invested

- **WHEN** a rebalance's AI returns targets whose weights sum to 0.8 and declares no cash fraction
- **THEN** the system SHALL scale the targets to fill 100% of the sizing base, exactly as before this change

#### Scenario: Declared cash and the maximum invested cap combine

- **WHEN** a session with guardrails enabled and a maximum invested percentage of 95% receives targets with a declared cash fraction of 0.3
- **THEN** the system SHALL invest at most 70% of the sizing base, and with a declared cash fraction of 0.02 it SHALL invest at most 95%

#### Scenario: Full cash exits every holding

- **WHEN** a rebalance's AI declares a cash fraction of 1.0
- **THEN** the system SHALL sell every held position and place no buys

#### Scenario: The prompt explains cash for every prompt version

- **WHEN** a rebalance runs for a session frozen on an older rebalance prompt version
- **THEN** the rebalance input SHALL still include the instruction that cash is declared as a fraction, never as a ticker

### Requirement: Cash pseudo-tickers are never traded by AI portfolios

The system SHALL maintain a fixed set of cash-like pseudo-tickers — `CASH`, `USD`, `$CASH`, and `$USD` (matched case-insensitively). An AI-portfolio rebalance (including the opening allocation) SHALL NOT present an asset with one of these tickers as a candidate, even when it is an eligible universe asset; SHALL drop any target allocation naming one of them, holding its weight as cash rather than redistributing it; and SHALL NOT add one of them to the universe through discovery. A position the session already holds in one of these tickers SHALL NOT be a target, so the rebalance SHALL sell it like any other holding absent from the targets. Strategy bots and the asset universe itself SHALL be unaffected.

#### Scenario: CASH is not offered to the AI

- **WHEN** the universe contains an eligible asset with ticker `CASH` within the session's asset scope
- **THEN** the candidate set presented to the rebalance AI SHALL NOT include it

#### Scenario: A CASH target becomes cash

- **WHEN** the rebalance AI returns targets A 0.6 and `CASH` 0.4 with no declared cash fraction
- **THEN** the system SHALL size A at 60% of the sizing base, hold the remaining 40% as cash, and place no order for `CASH`

#### Scenario: A held CASH position is exited

- **WHEN** a session holds shares of `CASH` and a rebalance runs
- **THEN** the system SHALL sell that position because it can never be a target

#### Scenario: CASH is not discovered

- **WHEN** the rebalance AI targets `USD`, which is not in the universe
- **THEN** the system SHALL NOT add `USD` to the universe

### Requirement: Asset-class cap applies only to a two-class scope

The maximum-per-asset-class guardrail SHALL apply only to a session whose asset scope is both stocks and crypto. For a session whose asset scope is stocks only or crypto only, the system SHALL neither enforce the per-class cap on the target weights nor tell the AI about it, whatever per-class value the session has persisted; the other guardrails (maximum per asset, minimum number of positions, maximum invested percentage) SHALL apply unchanged. A session with no persisted asset scope SHALL be treated as both. The rule SHALL be evaluated against the session's current scope at each rebalance, so that a session whose scope is later changed to both starts honouring its persisted per-class cap.

#### Scenario: Stocks-only session is not capped by asset class

- **WHEN** a stocks-only session with guardrails enabled, a persisted maximum per asset class of 60%, and a maximum invested percentage of 95% receives targets for ten equities
- **THEN** the system SHALL allow up to 95% of the sizing base to be invested, and the rebalance prompt SHALL NOT state a maximum per asset class

#### Scenario: Two-class session keeps its class cap

- **WHEN** a session whose asset scope is both, with guardrails enabled and a maximum per asset class of 60%, receives targets putting 80% in equities
- **THEN** the system SHALL cap equities at 60% of the sizing base as before

### Requirement: Candidates of a rebalance follow the session's universe

Where this specification speaks of the asset universe of a session, it SHALL mean the assets of the
session's own universe and, if the session includes it, the watchlist. A held stock that is in none of
these lists SHALL be handled like a held stock that is no longer an asset.

#### Scenario: Two portfolios with different universes

- **WHEN** one S&P 500 portfolio and one S&P MidCap 400 portfolio are rebalanced on the same day
- **THEN** each SHALL be decided on the assets of its own universe only

#### Scenario: Prices for stop-losses

- **WHEN** a portfolio holds a stock of the S&P MidCap 400 universe and has a stop-loss
- **THEN** the stop-loss SHALL be checked as for a stock of the S&P 500 universe
