# ai-paper-trading delta — fix-stale-equity-close-in-snapshots

## MODIFIED Requirements

### Requirement: Value equity positions at the last official close when the market is closed

The system SHALL value a session's open **equity** positions at the **last official
daily close** whenever the equity market is closed, rather than at a live intraday
quote, so that a session's valuation does not drift while the market it trades in is
closed. The last official close SHALL be the close of the **most recent completed
trading session** as of the valuation: after a trading day's close it is that same
day's close, and on a weekend or market holiday it is the prior trading day's close.
**Crypto** positions SHALL always be valued at their current live price, because
crypto trades around the clock.

A stored close that is **older** than the most recent completed trading session is
**stale** and SHALL NOT be used: valuing an equity from a stale close would report
the previous session's move a day late. A stale (or missing) stored close SHALL be
treated as "close unavailable" and the valuation SHALL fall back to a live quote
(immediately after the close a live quote reflects the official close), otherwise the
position's average cost, rather than failing the valuation. The staleness rule SHALL
never classify the prior trading day's close as stale on a non-trading day (for
example, Friday's close is fresh for a Saturday or Sunday valuation).

Whether the equity market is open SHALL be determined from the broker's market clock,
the same signal that governs weekend/holiday equity trading. When the equity market
is **open**, equity positions SHALL continue to be valued at current live quotes as
before.

This marking rule SHALL apply uniformly wherever this specification requires a
session's open positions to be "marked to market" or valued at "current market
quotes" — specifically the end-of-day value snapshot, the live session performance
KPI summary, the session's P&L and return reads, automated rebalance sizing against
the session's current marked-to-market value, and the consolidated daily-run learning
snapshot — so that every valuation path reports the same closed-market value.

Because equity positions are held flat at the last official close while the market is
closed, a session that holds only equities SHALL report no day-over-day value change
across a non-trading day (for example a weekend or a full market holiday), rather
than appearing to gain or lose from live-quote drift or from a lagged close arriving
late.

#### Scenario: Equities valued at the last official close while the market is closed

- **WHEN** a session's value is computed while the equity market is closed and the
  session holds equity positions
- **THEN** the system SHALL mark those equity positions to their last official daily
  close rather than a live intraday quote

#### Scenario: End-of-day valuation reflects the same day's close

- **WHEN** a session's value is computed after the close of a trading day and that
  day's official close is stored
- **THEN** the system SHALL mark the session's equity positions to **that day's**
  close, not the previous trading day's close

#### Scenario: Stale stored close falls back to a live quote

- **WHEN** a session's value is computed while the equity market is closed and an
  equity position's latest stored close is older than the most recent completed
  trading session
- **THEN** the system SHALL NOT use the stale close and SHALL fall back to a live
  quote if available, otherwise the position's average cost

#### Scenario: Prior trading day's close is fresh on a non-trading day

- **WHEN** a session's value is computed on a non-trading day (for example a
  Saturday) and the prior trading day's close is stored
- **THEN** the system SHALL treat that close as the last official close and use it,
  not classify it as stale

#### Scenario: Crypto still valued live while the equity market is closed

- **WHEN** a session's value is computed while the equity market is closed and the
  session holds crypto positions
- **THEN** the system SHALL value those crypto positions at their current live price,
  not at a stale close

#### Scenario: Equities valued live while the market is open

- **WHEN** a session's value is computed while the equity market is open
- **THEN** the system SHALL value its open equity positions at current live quotes,
  unchanged from prior behavior

#### Scenario: Stocks-only session is flat across a non-trading day

- **WHEN** a stocks-only session is valued on a non-trading day (for example a
  Saturday or a full market holiday) and again on the following trading-day marks
- **THEN** its equity value on the non-trading day SHALL equal the last official
  close, so it reports no day-over-day change attributable to live-quote drift or to
  a lagged close

#### Scenario: Close unavailable falls back without failing

- **WHEN** the equity market is closed and an equity position's last official close
  cannot be obtained
- **THEN** the system SHALL fall back to a live quote if available, otherwise the
  position's average cost, rather than failing the valuation
