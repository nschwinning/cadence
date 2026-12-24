import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import type {
  BacktestCreateRequest,
  BacktestListItem,
  BacktestListResponse,
  BacktestOptions,
  BacktestResult,
  BacktestRun,
  BacktestStatus,
  BacktestTradeListResponse,
  PortfolioBacktestCreateRequest,
  PortfolioBacktestRun,
} from '../types/api';

const BASE = '/api/v1/backtests';

/** Runs per page in the list. */
export const BACKTESTS_PAGE_SIZE = 20;

/** Trades per page in a result. */
export const BACKTEST_TRADES_PAGE_SIZE = 20;

/** How often views poll while a run is queued or running. */
export const LIVE_BACKTEST_POLL_MS = 3_000;

/** A report with many trades takes longer to build than other responses. */
const REPORT_TIMEOUT_MS = 120_000;

interface TradeQuery {
  readonly runId: string;
  readonly resultId: string;
  readonly ticker: string | null;
  readonly page: number;
}

/** Typed query keys for backtest queries. */
export const backtestKeys = {
  all: ['backtests'] as const,
  list: (page: number, allUsers: boolean) => ['backtests', 'list', page, allUsers] as const,
  options: ['backtests', 'options'] as const,
  detail: (runId: string) => ['backtests', 'detail', runId] as const,
  portfolioDetail: (runId: string) => ['backtests', 'portfolio', runId] as const,
  result: (runId: string, resultId: string) =>
    ['backtests', 'result', runId, resultId] as const,
  trades: (query: TradeQuery) => ['backtests', 'trades', query] as const,
};

/** Whether a run has not ended yet (so views keep polling). */
export function isLiveBacktest(status: BacktestStatus): boolean {
  return status === 'queued' || status === 'running';
}

export async function listBacktests(
  page: number,
  allUsers: boolean,
): Promise<BacktestListResponse> {
  const { data } = await apiClient.get<BacktestListResponse>(BASE, {
    params: {
      limit: BACKTESTS_PAGE_SIZE,
      offset: page * BACKTESTS_PAGE_SIZE,
      ...(allUsers ? { scope: 'all' } : {}),
    },
  });
  return data;
}

export async function getBacktestOptions(): Promise<BacktestOptions> {
  const { data } = await apiClient.get<BacktestOptions>(`${BASE}/options`);
  return data;
}

export async function getBacktest(runId: string): Promise<BacktestRun> {
  const { data } = await apiClient.get<BacktestRun>(`${BASE}/${runId}`);
  return data;
}

export async function startBacktest(request: BacktestCreateRequest): Promise<BacktestRun> {
  const { data } = await apiClient.post<BacktestRun>(BASE, request);
  return data;
}

export async function getPortfolioBacktest(runId: string): Promise<PortfolioBacktestRun> {
  const { data } = await apiClient.get<PortfolioBacktestRun>(`${BASE}/portfolio/${runId}`);
  return data;
}

export async function startPortfolioBacktest(
  request: PortfolioBacktestCreateRequest,
): Promise<PortfolioBacktestRun> {
  const { data } = await apiClient.post<PortfolioBacktestRun>(`${BASE}/portfolio`, request);
  return data;
}

/** Cancels a run of either kind. */
export async function cancelBacktest(runId: string): Promise<BacktestListItem> {
  const { data } = await apiClient.post<BacktestListItem>(`${BASE}/${runId}/cancel`);
  return data;
}

export async function deleteBacktest(runId: string): Promise<void> {
  await apiClient.delete(`${BASE}/${runId}`);
}

export async function getBacktestResult(
  runId: string,
  resultId: string,
): Promise<BacktestResult> {
  const { data } = await apiClient.get<BacktestResult>(`${BASE}/${runId}/results/${resultId}`);
  return data;
}

export async function listBacktestTrades({
  runId,
  resultId,
  ticker,
  page,
}: TradeQuery): Promise<BacktestTradeListResponse> {
  const { data } = await apiClient.get<BacktestTradeListResponse>(
    `${BASE}/${runId}/results/${resultId}/trades`,
    {
      params: {
        limit: BACKTEST_TRADES_PAGE_SIZE,
        offset: page * BACKTEST_TRADES_PAGE_SIZE,
        ...(ticker === null ? {} : { ticker }),
      },
    },
  );
  return data;
}

/**
 * Save a run's report ZIP. It goes through the API client because a plain link would
 * not send the signed-in user's token.
 */
export async function downloadBacktestReport(
  run: Pick<BacktestListItem, 'id' | 'created_at'>,
): Promise<void> {
  const { data } = await apiClient.get<Blob>(`${BASE}/${run.id}/report`, {
    responseType: 'blob',
    timeout: REPORT_TIMEOUT_MS,
  });
  const url = URL.createObjectURL(data);
  const link = document.createElement('a');
  link.href = url;
  link.download = `backtest-${run.created_at.slice(0, 10)}-${run.id.slice(0, 8)}.zip`;
  link.click();
  URL.revokeObjectURL(url);
}

/** One page of runs, newest first; polls while one of them is queued or running. */
export function useBacktests(page: number, allUsers: boolean) {
  return useQuery<BacktestListResponse>({
    queryKey: backtestKeys.list(page, allUsers),
    queryFn: () => listBacktests(page, allUsers),
    placeholderData: keepPreviousData,
    refetchInterval: (query) =>
      query.state.data?.items.some((run) => isLiveBacktest(run.status))
        ? LIVE_BACKTEST_POLL_MS
        : false,
  });
}

/** Defaults and limits for the start form. */
export function useBacktestOptions() {
  return useQuery<BacktestOptions>({
    queryKey: backtestKeys.options,
    queryFn: getBacktestOptions,
  });
}

function pollWhileLive(run: Pick<BacktestListItem, 'status'> | undefined): number | false {
  return run !== undefined && isLiveBacktest(run.status) ? LIVE_BACKTEST_POLL_MS : false;
}

/** One bot run with its ranked combinations; polls while it is queued or running. */
export function useBacktest(runId: string) {
  return useQuery<BacktestRun>({
    queryKey: backtestKeys.detail(runId),
    queryFn: () => getBacktest(runId),
    refetchInterval: (query) => pollWhileLive(query.state.data),
  });
}

/** One portfolio run with its result; polls while it is queued or running. */
export function usePortfolioBacktest(runId: string) {
  return useQuery<PortfolioBacktestRun>({
    queryKey: backtestKeys.portfolioDetail(runId),
    queryFn: () => getPortfolioBacktest(runId),
    refetchInterval: (query) => pollWhileLive(query.state.data),
  });
}

/** One combination's result with both periods. */
export function useBacktestResult(runId: string, resultId: string) {
  return useQuery<BacktestResult>({
    queryKey: backtestKeys.result(runId, resultId),
    queryFn: () => getBacktestResult(runId, resultId),
  });
}

/** One page of a result's trades, optionally of one stock. */
export function useBacktestTrades(query: TradeQuery) {
  return useQuery<BacktestTradeListResponse>({
    queryKey: backtestKeys.trades(query),
    queryFn: () => listBacktestTrades(query),
    placeholderData: keepPreviousData,
  });
}

/** Queue a bot run; the list then shows it and polls its progress. */
export function useStartBacktest() {
  const queryClient = useQueryClient();
  return useMutation<BacktestRun, unknown, BacktestCreateRequest>({
    mutationFn: startBacktest,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: backtestKeys.all }),
  });
}

/** Queue a portfolio run; the list then shows it and polls its progress. */
export function useStartPortfolioBacktest() {
  const queryClient = useQueryClient();
  return useMutation<PortfolioBacktestRun, unknown, PortfolioBacktestCreateRequest>({
    mutationFn: startPortfolioBacktest,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: backtestKeys.all }),
  });
}

/** Cancel a queued or running run of either kind. */
export function useCancelBacktest() {
  const queryClient = useQueryClient();
  return useMutation<BacktestListItem, unknown, string>({
    mutationFn: cancelBacktest,
    // Also after a refusal: the run has then ended in the meantime.
    onSettled: () => queryClient.invalidateQueries({ queryKey: backtestKeys.all }),
  });
}

/** Delete an ended run with its results. */
export function useDeleteBacktest() {
  const queryClient = useQueryClient();
  return useMutation<void, unknown, string>({
    mutationFn: deleteBacktest,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: backtestKeys.all }),
  });
}

/** Save a run's report ZIP in the browser. */
export function useDownloadBacktestReport() {
  return useMutation<void, unknown, Pick<BacktestListItem, 'id' | 'created_at'>>({
    mutationFn: downloadBacktestReport,
  });
}
