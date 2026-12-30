import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement, type ReactNode } from 'react';
import { apiClient } from './client';
import {
  isTerminalOrderStatus,
  paperTradingKeys,
  useChangeSessionBenchmark,
  useChangeSessionChurnControl,
  useChangeSessionScope,
  useIncreaseSessionCapital,
  useSessionKpis,
  useSessionOrderSync,
  useSessions,
  useSessionsValueComparison,
} from './paperTrading';
import { dashboardKeys } from './dashboard';
import type {
  PaperTrade,
  PaperTradeReconcileResult,
  PaperTradingSession,
  SessionValueComparisonResponse,
} from '../types/api';

// Mock the shared axios client rather than the network.
vi.mock('./client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
  },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedPut = vi.mocked(apiClient.put);

function makeTrade(orderStatus: string): PaperTrade {
  return {
    id: 'trade-1',
    session_id: 'sess-1',
    ai_portfolio_event_id: null,
    ticker: 'AAPL',
    side: 'buy',
    quantity: 5,
    price: 20,
    notional: 100,
    signal_type: 'entry',
    executed_at: '2026-09-14T00:00:00Z',
    order_id: 'o1',
    order_status: orderStatus,
    filled_price: null,
    filled_at: null,
  };
}

function makeResult(orderStatus: string): PaperTradeReconcileResult {
  return {
    trades_seen: 1,
    trades_reconciled: 1,
    trades_filled: orderStatus === 'filled' ? 1 : 0,
    trades_basis_corrected: 0,
    trades: [makeTrade(orderStatus)],
  };
}

function wrapper(queryClient: QueryClient) {
  return ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client: queryClient }, children);
}

describe('paperTradingKeys factory', () => {
  it('builds the order-sync key', () => {
    expect(paperTradingKeys.orderSync('sess-1')).toEqual([
      'paper-trading',
      'session',
      'sess-1',
      'order-sync',
    ]);
  });

  it('builds the kpis key', () => {
    expect(paperTradingKeys.kpis('sess-1')).toEqual([
      'paper-trading',
      'session',
      'sess-1',
      'kpis',
    ]);
  });

  it('builds the benchmarks key', () => {
    expect(paperTradingKeys.benchmarks()).toEqual([
      'paper-trading',
      'benchmarks',
    ]);
  });

  it('builds the value-comparison key', () => {
    expect(paperTradingKeys.valueComparison()).toEqual([
      'paper-trading',
      'sessions',
      'value-history-comparison',
    ]);
  });
});

describe('useSessionsValueComparison', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('GETs the comparison endpoint and returns the parsed response', async () => {
    const response: SessionValueComparisonResponse = {
      sessions: [
        {
          session_id: 'sess-1',
          label: 'Alpha',
          allocated_capital: 100000,
          points: [{ snapshot_date: '2026-01-04', total_value: 101000 }],
        },
      ],
    };
    mockedGet.mockResolvedValue({ data: response });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    const { result } = renderHook(() => useSessionsValueComparison(), {
      wrapper: wrapper(queryClient),
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedGet).toHaveBeenCalledWith(
      '/api/v1/paper-trading/sessions/value-history-comparison',
    );
    expect(result.current.data).toEqual(response);
  });
});

describe('useChangeSessionBenchmark', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  function makeSession(benchmark: string): PaperTradingSession {
    return {
      id: 'sess-1',
      portfolio_id: 'p1',
      portfolio_name: 'P',
      strategy_key: 'ai-momentum',
      status: 'active',
      allocated_capital: 10000,
      contributed_capital: 10000,
      max_allocation_pct: 1,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
      last_run_at: null,
      total_trades: 0,
      total_pnl: 0,
      session_metadata: null,
      schedule_mode: 'manual',
      rebalance_cadence: 'daily',
      archived_at: null,
      rebalance_prompt_version: 1,
      benchmark,
      asset_types: 'both',
      universe: 'sp500',
      use_technical_indicators: false,
      stop_loss_enabled: false,
      stop_loss_pct: null,
      risk_guardrails_enabled: false,
      max_asset_class_pct: null,
      min_positions: null,
      max_invested_pct: null,
      learning_feedback_enabled: false,
      learning_feedback_window: null,
      use_fundamentals: false,
      use_price_ml: false,
      use_news_sentiment: false,
      include_watchlist: false,
      churn_control_enabled: false,
      churn_min_trade_usd: 100,
      churn_drift_band_pct: 0.02,
      churn_min_holding_days: 5,
      model: 'gpt-5-mini',
      current_value: 10000,
      realised_pnl: 0,
      unrealised_pnl: 0,
      holdings: [],
    };
  }

  it('PUTs to the benchmark endpoint and refreshes every session-dependent view', async () => {
    mockedPut.mockResolvedValue({ data: makeSession('DJIA') });

    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(() => useChangeSessionBenchmark('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    result.current.mutate('DJIA');

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedPut).toHaveBeenCalledWith(
      '/api/v1/paper-trading/sessions/sess-1/benchmark',
      { benchmark: 'DJIA' },
    );
    // The KPI + value-history queries are children of `paperTradingKeys.all`, so
    // the parent invalidation covers them; the dashboard + runs views refresh too.
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: dashboardKeys.all });
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ['ai-portfolio', 'runs'],
    });
  });

  it('PUTs to the scope endpoint and refreshes the same views as the benchmark hook', async () => {
    mockedPut.mockResolvedValue({ data: { ...makeSession('SP500'), asset_types: 'stocks' } });

    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(() => useChangeSessionScope('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    result.current.mutate('stocks');

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedPut).toHaveBeenCalledWith(
      '/api/v1/paper-trading/sessions/sess-1/scope',
      { asset_types: 'stocks' },
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: dashboardKeys.all });
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ['ai-portfolio', 'runs'],
    });
  });

  it('PUTs to the churn-control endpoint and refreshes the session', async () => {
    mockedPut.mockResolvedValue({
      data: { ...makeSession('SP500'), churn_control_enabled: true },
    });

    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(() => useChangeSessionChurnControl('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    const change = {
      enabled: true,
      min_trade_usd: 250,
      drift_band_pct: 0.03,
      min_holding_days: 7,
    };
    result.current.mutate(change);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedPut).toHaveBeenCalledWith(
      '/api/v1/paper-trading/sessions/sess-1/churn-control',
      change,
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
  });

  it('POSTs to the capital endpoint and refreshes every session-dependent view', async () => {
    mockedPost.mockResolvedValue({
      data: { ...makeSession('SP500'), allocated_capital: 12500, contributed_capital: 12500 },
    });

    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(() => useIncreaseSessionCapital('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    result.current.mutate(2500);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/paper-trading/sessions/sess-1/capital',
      { amount: 2500 },
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: dashboardKeys.all });
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ['ai-portfolio', 'runs'],
    });
  });
});

describe('isTerminalOrderStatus', () => {
  it('is true only for filled/cancelled/rejected', () => {
    expect(isTerminalOrderStatus('filled')).toBe(true);
    expect(isTerminalOrderStatus('cancelled')).toBe(true);
    expect(isTerminalOrderStatus('rejected')).toBe(true);
    expect(isTerminalOrderStatus('submitted')).toBe(false);
    expect(isTerminalOrderStatus('pending')).toBe(false);
    expect(isTerminalOrderStatus('partially_filled')).toBe(false);
  });
});

describe('useSessionOrderSync polling', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('reconciles on mount, polls while non-terminal, and stops once terminal', async () => {
    let current = makeResult('submitted');
    mockedPost.mockImplementation(() => Promise.resolve({ data: current }));

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    renderHook(() => useSessionOrderSync('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    // Initial reconcile on mount.
    await vi.advanceTimersByTimeAsync(0);
    expect(mockedPost).toHaveBeenCalledTimes(1);
    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/paper-trading/sessions/sess-1/reconcile',
      {},
    );

    // Still open -> poll fires another reconcile.
    await vi.advanceTimersByTimeAsync(1500);
    expect(mockedPost).toHaveBeenCalledTimes(2);

    // Trade fills; the next poll observes the terminal status and stops.
    current = makeResult('filled');
    await vi.advanceTimersByTimeAsync(1500);
    expect(mockedPost).toHaveBeenCalledTimes(3);

    // No further polling once every trade is terminal.
    await vi.advanceTimersByTimeAsync(6000);
    expect(mockedPost).toHaveBeenCalledTimes(3);
  });

  it('does not poll when the first reconcile is already terminal', async () => {
    mockedPost.mockResolvedValue({ data: makeResult('filled') });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    renderHook(() => useSessionOrderSync('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    await vi.advanceTimersByTimeAsync(0);
    expect(mockedPost).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(6000);
    expect(mockedPost).toHaveBeenCalledTimes(1);
  });

  it('is disabled (never reconciles) while the session id is empty', async () => {
    mockedPost.mockResolvedValue({ data: makeResult('submitted') });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    renderHook(() => useSessionOrderSync(''), { wrapper: wrapper(queryClient) });

    await vi.advanceTimersByTimeAsync(3000);
    expect(mockedPost).not.toHaveBeenCalled();
  });

  it('invalidates the trades query as statuses change', async () => {
    mockedPost.mockResolvedValue({ data: makeResult('submitted') });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');

    renderHook(() => useSessionOrderSync('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    await vi.advanceTimersByTimeAsync(0);
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: paperTradingKeys.tradesPrefix('sess-1'),
    });
    // New fills move the session's value, so the dashboard equity curve and
    // hero/leaderboard tiles that aggregate it must refresh too.
    expect(invalidate).toHaveBeenCalledWith({ queryKey: dashboardKeys.all });
  });
});

describe('live ~30s refresh of the marked-to-market reads', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('useSessions refetches once per ~30s without a storm', async () => {
    mockedGet.mockResolvedValue({ data: { items: [], total: 0 } });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    renderHook(() => useSessions(), { wrapper: wrapper(queryClient) });

    // Initial fetch on mount.
    await vi.advanceTimersByTimeAsync(0);
    expect(mockedGet).toHaveBeenCalledTimes(1);

    // Nothing fires before the interval elapses (no storm).
    await vi.advanceTimersByTimeAsync(29_000);
    expect(mockedGet).toHaveBeenCalledTimes(1);

    // One refetch at ~30s, then one more at ~60s.
    await vi.advanceTimersByTimeAsync(1_000);
    expect(mockedGet).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(mockedGet).toHaveBeenCalledTimes(3);
  });

  it('useSessionKpis refetches once per ~30s', async () => {
    mockedGet.mockResolvedValue({ data: {} });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    renderHook(() => useSessionKpis('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    await vi.advanceTimersByTimeAsync(0);
    expect(mockedGet).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(mockedGet).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(mockedGet).toHaveBeenCalledTimes(3);
  });

  it('does not leak polling to a non-live query on the same client', async () => {
    mockedGet.mockResolvedValue({ data: { sessions: [] } });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    // The comparison hook sets no refetchInterval — it must stay at one fetch.
    renderHook(() => useSessionsValueComparison(), {
      wrapper: wrapper(queryClient),
    });

    await vi.advanceTimersByTimeAsync(0);
    expect(mockedGet).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(120_000);
    expect(mockedGet).toHaveBeenCalledTimes(1);
  });
});
