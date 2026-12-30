/** Shared test fixtures for the dashboard overview components. */

import type {
  DashboardAiCosts,
  DashboardHoldingsOverlap,
  DashboardOverview,
  DashboardSessionPerformance,
} from '../../types/api';

/** Build a session performance row with sensible defaults. */
export function makeSession(
  overrides: Partial<DashboardSessionPerformance> = {},
): DashboardSessionPerformance {
  return {
    id: 'session-a',
    label: 'Portfolio A',
    kind: 'ai',
    allocated_capital: 10000,
    current_value: 11000,
    pnl: 1000,
    realised_pnl: 600,
    unrealised_pnl: 400,
    fees: 2,
    points: [
      { date: '2026-06-01', value: 10000 },
      { date: '2026-06-15', value: 11000 },
    ],
    contributions: [{ effective_date: '2026-06-01', amount: 10000 }],
    benchmark_value: 10500,
    ...overrides,
  };
}

/** Build a deterministic-bot session performance row (kind `'bot'`). */
export function makeBotSession(
  overrides: Partial<DashboardSessionPerformance> = {},
): DashboardSessionPerformance {
  return makeSession({
    id: 'bot-a',
    label: 'Bot A',
    kind: 'bot',
    ...overrides,
  });
}

/** Build a full overview payload with sensible defaults. */
export function makeOverview(
  overrides: Partial<DashboardOverview> = {},
): DashboardOverview {
  return {
    range: '1M',
    sessions: [makeSession()],
    automation: {
      latest_run: {
        id: 'run-1',
        event_type: 'REBALANCE',
        status: 'COMPLETED',
        created_at: '2026-06-15T13:40:00Z',
        session_id: 'session-a',
      },
      in_flight: false,
      failed_in_range: 0,
      next_run_approx: '2026-06-16T13:35:00Z',
      next_run_is_approximate: true,
    failing_sessions: [],
    retired_model_sessions: [],
    },
    recent_activity: [
      {
        id: 'run-1',
        session_id: 'session-a',
        session_label: 'Portfolio A',
        kind: 'REBALANCE',
        status: 'COMPLETED',
        created_at: '2026-06-15T13:40:00Z',
      },
    ],
    universe_balances: [
      {
        universe: 'sp500',
        name: 'S&P 500',
        total: 120,
        eligible: 90,
        ineligible: 30,
        sectors_count: 8,
        top_sector_key: 'technology',
        top_sector_share: 0.25,
        top_category_key: 'stock',
        top_category_share: 0.6,
      },
    ],
    universe_performers: {
      best: [
        { asset_id: 1, ticker: 'TECH', name: 'Tech Co', return_pct: 0.2 },
      ],
      worst: [
        { asset_id: 2, ticker: 'FIN', name: 'Fin Co', return_pct: -0.1 },
      ],
    },
    benchmark_series: [],
    market_open: true,
    tick_health: {
      latest: {
        ran_at: '2026-06-15T14:00:00Z',
        market_open: true,
        processed: 2,
        skipped: 0,
        failed: 0,
        reconciled: 0,
        error: null,
      },
      stale: false,
      failing_bots: [],
    },
    broker_reachable: true,
    ...overrides,
  };
}

/** Build a per-portfolio AI cost breakdown payload with sensible defaults. */
export function makeAiCosts(
  overrides: Partial<DashboardAiCosts> = {},
): DashboardAiCosts {
  return {
    portfolios: [
      { session_id: 'session-a', label: 'Portfolio A', ai_cost_usd: 1.5 },
    ],
    orchestrators: [],
    total_ai_cost_usd: 1.5,
    ...overrides,
  };
}

/** Build a holdings-overlap payload: three portfolios with positions. */
export function makeHoldingsOverlap(
  overrides: Partial<DashboardHoldingsOverlap> = {},
): DashboardHoldingsOverlap {
  return {
    portfolio_count: 3,
    invested_portfolio_count: 3,
    pairs: [
      {
        a_id: 'a',
        a_label: 'Portfolio A',
        b_id: 'b',
        b_label: 'Portfolio B',
        overlap: 0.82,
        shared_count: 3,
        shared_tickers: ['AAPL', 'MSFT', 'NVDA'],
      },
      {
        a_id: 'a',
        a_label: 'Portfolio A',
        b_id: 'c',
        b_label: 'Portfolio C',
        overlap: 0.25,
        shared_count: 1,
        shared_tickers: ['AAPL'],
      },
      {
        a_id: 'b',
        a_label: 'Portfolio B',
        b_id: 'c',
        b_label: 'Portfolio C',
        overlap: 0,
        shared_count: 0,
        shared_tickers: [],
      },
    ],
    common_holdings: [
      { ticker: 'AAPL', holder_count: 3, combined_market_value: 12345.5 },
      { ticker: 'MSFT', holder_count: 2, combined_market_value: 8000 },
    ],
    ...overrides,
  };
}
