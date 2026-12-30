import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement, type ReactNode } from 'react';
import { apiClient } from './client';
import {
  LIVE_BACKTEST_POLL_MS,
  downloadBacktestReport,
  listBacktestTrades,
  useBacktest,
  useBacktests,
  usePortfolioBacktest,
  useStartBacktest,
  useStartPortfolioBacktest,
} from './backtests';
import { makePortfolioRun, makeRun, makeRunSummary } from '../pages/backtests/backtestFixtures';

vi.mock('./client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return createElement(QueryClientProvider, { client }, children);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('polling', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('polls a running backtest and stops once it has ended', async () => {
    mockedGet
      .mockResolvedValueOnce({ data: makeRun({ status: 'running', combinations_done: 1 }) })
      .mockResolvedValue({ data: makeRun({ status: 'succeeded' }) });
    const { result } = renderHook(() => useBacktest('run-1'), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe('running'));

    await act(() => vi.advanceTimersByTimeAsync(LIVE_BACKTEST_POLL_MS));
    await waitFor(() => expect(result.current.data?.status).toBe('succeeded'));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_BACKTEST_POLL_MS * 5));

    expect(mockedGet).toHaveBeenCalledTimes(2);
  });

  it('polls a running portfolio backtest and stops once it has ended', async () => {
    mockedGet
      .mockResolvedValueOnce({ data: makePortfolioRun({ status: 'running', result: null }) })
      .mockResolvedValue({ data: makePortfolioRun() });
    const { result } = renderHook(() => usePortfolioBacktest('run-1'), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe('running'));

    await act(() => vi.advanceTimersByTimeAsync(LIVE_BACKTEST_POLL_MS));
    await waitFor(() => expect(result.current.data?.status).toBe('succeeded'));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_BACKTEST_POLL_MS * 5));

    expect(mockedGet).toHaveBeenCalledTimes(2);
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/backtests/portfolio/run-1');
  });

  it('polls the list only while one of its runs is live', async () => {
    mockedGet
      .mockResolvedValueOnce({ data: { items: [makeRunSummary({ status: 'queued' })], total: 1 } })
      .mockResolvedValue({ data: { items: [makeRunSummary()], total: 1 } });
    const { result } = renderHook(() => useBacktests(0, false), { wrapper });
    await waitFor(() => expect(result.current.data?.items[0]?.status).toBe('queued'));

    await act(() => vi.advanceTimersByTimeAsync(LIVE_BACKTEST_POLL_MS));
    await waitFor(() => expect(result.current.data?.items[0]?.status).toBe('succeeded'));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_BACKTEST_POLL_MS * 5));

    expect(mockedGet).toHaveBeenCalledTimes(2);
  });
});

it('asks for the requested page and for every user’s runs', async () => {
  mockedGet.mockResolvedValue({ data: { items: [], total: 0 } });
  const { result } = renderHook(() => useBacktests(2, true), { wrapper });
  await waitFor(() => expect(result.current.isSuccess).toBe(true));

  expect(mockedGet).toHaveBeenCalledWith('/api/v1/backtests', {
    params: { limit: 20, offset: 40, scope: 'all' },
  });
});

it('reloads the list after a run was started', async () => {
  mockedGet.mockResolvedValue({ data: { items: [], total: 0 } });
  mockedPost.mockResolvedValue({ data: makeRun({ status: 'queued' }) });
  const { result } = renderHook(
    () => ({ list: useBacktests(0, false), start: useStartBacktest() }),
    { wrapper },
  );
  await waitFor(() => expect(result.current.list.isSuccess).toBe(true));

  act(() =>
    result.current.start.mutate({
      preset_keys: ['rsi_course'],
      bar_sizes: ['1Day'],
      tickers: null,
      start: '2025-12-22',
      end: '2026-12-21',
      initial_capital: 10_000,
      test_share: 0.3,
      fee_bps: 0,
      slippage_bps: 3,
      feed: 'iex',
    }),
  );

  await waitFor(() => expect(mockedGet).toHaveBeenCalledTimes(2));
});

it('reloads the list after a portfolio run was started', async () => {
  mockedGet.mockResolvedValue({ data: { items: [], total: 0 } });
  mockedPost.mockResolvedValue({ data: makePortfolioRun({ status: 'queued', result: null }) });
  const { result } = renderHook(
    () => ({ list: useBacktests(0, false), start: useStartPortfolioBacktest() }),
    { wrapper },
  );
  await waitFor(() => expect(result.current.list.isSuccess).toBe(true));
  const request = {
    universe: 'sp500',
    start: '2017-02-01',
    end: '2026-12-21',
    initial_capital: 10_000,
    fee_bps: 0,
    slippage_bps: 3,
    feed: 'sip',
  } as const;

  act(() => result.current.start.mutate(request));

  await waitFor(() => expect(mockedGet).toHaveBeenCalledTimes(2));
  expect(mockedPost).toHaveBeenCalledWith('/api/v1/backtests/portfolio', request);
});

it('filters trades by stock only when one is chosen', async () => {
  mockedGet.mockResolvedValue({ data: { items: [], total: 0 } });

  await listBacktestTrades({ runId: 'r', resultId: 's', ticker: null, page: 0 });
  await listBacktestTrades({ runId: 'r', resultId: 's', ticker: 'AAPL', page: 1 });

  const url = '/api/v1/backtests/r/results/s/trades';
  expect(mockedGet).toHaveBeenNthCalledWith(1, url, { params: { limit: 20, offset: 0 } });
  expect(mockedGet).toHaveBeenNthCalledWith(2, url, {
    params: { limit: 20, offset: 20, ticker: 'AAPL' },
  });
});

describe('report download', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('saves the ZIP under the run’s name', async () => {
    const zip = new Blob(['zip']);
    mockedGet.mockResolvedValue({ data: zip });
    const createObjectURL = vi.fn(() => 'blob:report');
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL: vi.fn() });
    const saved: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(`${this.href} ${this.download}`);
    });

    await downloadBacktestReport(makeRunSummary());

    expect(createObjectURL).toHaveBeenCalledWith(zip);
    expect(saved).toEqual(['blob:report backtest-2026-12-22-0a1b2c3d.zip']);
  });
});
