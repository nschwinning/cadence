import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement, type ReactNode } from 'react';
import { apiClient, REQUEST_TIMEOUT_MS } from './client';
import {
  CLOSE_REQUEST_TIMEOUT_MS,
  aiPortfolioKeys,
  closeSession,
  isTerminalEventStatus,
  useBuildRulesPortfolio,
  useBuildStatus,
  useCloseSession,
  useRebalanceSession,
} from './aiPortfolio';
import { paperTradingKeys } from './paperTrading';
import { dashboardKeys } from './dashboard';
import { orderKeys } from './orders';
import { portfolioKeys } from './portfolios';
import type { AIEventStatus, AIPortfolioEvent } from '../types/api';

// Mock the shared axios client rather than the network.
vi.mock('./client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
  },
  REQUEST_TIMEOUT_MS: 20_000,
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);

function makeEvent(status: AIEventStatus): AIPortfolioEvent {
  return {
    id: 'evt-1',
    session_id: 'sess-1',
    portfolio_id: 'port-1',
    event_type: 'build',
    status,
    request_payload: null,
    result_payload: null,
    actions_taken: null,
    research: null,
    trend_context: null,
    error: null,
    duration_ms: null,
    model: null,
    created_at: '2026-09-14T00:00:00Z',
    updated_at: '2026-09-14T00:00:00Z',
  };
}

function wrapper(queryClient: QueryClient) {
  return ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client: queryClient }, children);
}

describe('aiPortfolioKeys factory', () => {
  it('builds hierarchical keys', () => {
    expect(aiPortfolioKeys.all).toEqual(['ai-portfolio']);
    expect(aiPortfolioKeys.buildStatus('evt-1')).toEqual([
      'ai-portfolio',
      'build-status',
      'evt-1',
    ]);
    expect(aiPortfolioKeys.sessionEventsPrefix('sess-1')).toEqual([
      'ai-portfolio',
      'session',
      'sess-1',
      'events',
    ]);
    expect(aiPortfolioKeys.sessionEvents('sess-1')).toEqual([
      'ai-portfolio',
      'session',
      'sess-1',
      'events',
      0,
    ]);
    expect(aiPortfolioKeys.sessionEvents('sess-1', 5)).toEqual([
      'ai-portfolio',
      'session',
      'sess-1',
      'events',
      5,
    ]);
  });
});

describe('isTerminalEventStatus', () => {
  it('is true only for succeeded/partial/failed/skipped', () => {
    expect(isTerminalEventStatus('succeeded')).toBe(true);
    expect(isTerminalEventStatus('partial')).toBe(true);
    expect(isTerminalEventStatus('failed')).toBe(true);
    expect(isTerminalEventStatus('skipped')).toBe(true);
    expect(isTerminalEventStatus('queued')).toBe(false);
    expect(isTerminalEventStatus('running')).toBe(false);
  });
});

describe('useBuildRulesPortfolio', () => {
  it('sends the chosen rules and returns the queued build', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-9', status: 'queued' } });
    const { result } = renderHook(() => useBuildRulesPortfolio(), {
      wrapper: wrapper(new QueryClient()),
    });
    const request = {
      rule_version: 'without_indicators',
      rebalance_cadence: 'weekly',
      allocated_capital: 10000,
      include_watchlist: true,
      universe: 'sp500',
      benchmark: 'SP500',
      stop_loss_enabled: false,
      stop_loss_pct: null,
      churn_control_enabled: false,
    } as const;

    result.current.mutate(request);

    await waitFor(() => expect(result.current.data?.event_id).toBe('evt-9'));
    expect(mockedPost).toHaveBeenCalledWith('/api/v1/portfolios/rules', request);
  });
});

describe('useBuildStatus polling', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('polls while non-terminal and stops once terminal', async () => {
    let current = makeEvent('running');
    mockedGet.mockImplementation(() => Promise.resolve({ data: current }));

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    renderHook(() => useBuildStatus('evt-1'), { wrapper: wrapper(queryClient) });

    // Initial fetch.
    await vi.advanceTimersByTimeAsync(0);
    expect(mockedGet).toHaveBeenCalledTimes(1);

    // Still running -> poll fires another fetch.
    await vi.advanceTimersByTimeAsync(1500);
    expect(mockedGet).toHaveBeenCalledTimes(2);

    // Reaches a terminal status; next poll observes it and stops.
    current = makeEvent('succeeded');
    await vi.advanceTimersByTimeAsync(1500);
    expect(mockedGet).toHaveBeenCalledTimes(3);

    // No further polling once terminal.
    await vi.advanceTimersByTimeAsync(6000);
    expect(mockedGet).toHaveBeenCalledTimes(3);
  });

  it('is disabled (never fetches) while the id is null', async () => {
    mockedGet.mockResolvedValue({ data: makeEvent('running') });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    renderHook(() => useBuildStatus(null), { wrapper: wrapper(queryClient) });

    await vi.advanceTimersByTimeAsync(3000);
    expect(mockedGet).not.toHaveBeenCalled();
  });
});

describe('session mutations refresh every dependent view', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('rebalance invalidates the session events, sessions, dashboard and runs', async () => {
    mockedPost.mockResolvedValue({
      data: { event_id: 'evt-1', status: 'queued', started: true },
    });

    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(() => useRebalanceSession('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    result.current.mutate();

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(invalidate).toHaveBeenCalledWith({
      queryKey: aiPortfolioKeys.sessionEventsPrefix('sess-1'),
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: dashboardKeys.all });
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ['ai-portfolio', 'runs'],
    });
  });

  it('close invalidates the session events, all runs, sessions and dashboard', async () => {
    mockedPost.mockResolvedValue({
      data: { event: makeEvent('succeeded'), trades: [], closed_positions: [] },
    });

    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(() => useCloseSession('sess-1'), {
      wrapper: wrapper(queryClient),
    });

    result.current.mutate();

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(invalidate).toHaveBeenCalledWith({
      queryKey: aiPortfolioKeys.sessionEventsPrefix('sess-1'),
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: aiPortfolioKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: dashboardKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: portfolioKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: orderKeys.all });
  });
});

describe('closeSession', () => {
  it('posts with the close-specific timeout, longer than the shared default', async () => {
    mockedPost.mockResolvedValue({
      data: { event: makeEvent('succeeded'), trades: [], closed_positions: [] },
    });

    await closeSession('sess-1');

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/sessions/sess-1/close',
      {},
      { timeout: CLOSE_REQUEST_TIMEOUT_MS },
    );
    expect(CLOSE_REQUEST_TIMEOUT_MS).toBeGreaterThan(REQUEST_TIMEOUT_MS);
  });
});
