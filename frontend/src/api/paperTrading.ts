import { useEffect } from 'react';
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import { apiClient } from './client';
import { dashboardKeys } from './dashboard';
import { orderKeys } from './orders';
import { portfolioKeys } from './portfolios';
import type {
  BenchmarkCatalogEntry,
  ClosedPositionListResponse,
  ModelCatalogEntry,
  ModelMigrateResponse,
  PaperTradeListResponse,
  PaperTradeReconcileResult,
  PaperTradingSession,
  PaperTradingSessionKpis,
  PaperTradingSessionListResponse,
  SessionChurnControlChange,
  SessionRunListResponse,
  SessionSectorPerformance,
  SessionStatus,
  SessionValueComparisonResponse,
  SessionValueHistoryResponse,
} from '../types/api';

/** How often the order-sync poll re-reconciles while a trade is still open. */
const POLL_INTERVAL_MS = 1500;

/** Order statuses that will never change again (mirrors the backend terminal set). */
const TERMINAL_ORDER_STATUSES = new Set(['filled', 'cancelled', 'rejected']);

/** Whether an order status is terminal, so reconciliation can stop polling. */
export function isTerminalOrderStatus(status: string): boolean {
  return TERMINAL_ORDER_STATUSES.has(status);
}

/** Parameters that identify a paper-trading sessions list query. */
export interface SessionsListParams {
  status?: SessionStatus;
  includeArchived?: boolean;
  /** Admins only: every user's sessions instead of their own. */
  allUsers?: boolean;
  limit: number;
}

/** Default sessions list parameters (matches the backend defaults). */
export const DEFAULT_SESSIONS_PARAMS: SessionsListParams = { limit: 50 };

/** Typed query keys for paper-trading queries. */
export const paperTradingKeys = {
  all: ['paper-trading'] as const,
  sessions: (params: SessionsListParams) =>
    ['paper-trading', 'sessions', params] as const,
  tradesPrefix: (sessionId: string) =>
    ['paper-trading', 'session', sessionId, 'trades'] as const,
  trades: (sessionId: string, offset = 0) =>
    ['paper-trading', 'session', sessionId, 'trades', offset] as const,
  runsPrefix: (sessionId: string) =>
    ['paper-trading', 'session', sessionId, 'runs'] as const,
  runs: (sessionId: string, offset = 0) =>
    ['paper-trading', 'session', sessionId, 'runs', offset] as const,
  positionsPrefix: (sessionId: string) =>
    ['paper-trading', 'session', sessionId, 'positions'] as const,
  positions: (sessionId: string, offset = 0) =>
    ['paper-trading', 'session', sessionId, 'positions', offset] as const,
  valueHistory: (sessionId: string) =>
    ['paper-trading', 'session', sessionId, 'value-history'] as const,
  valueComparison: () =>
    ['paper-trading', 'sessions', 'value-history-comparison'] as const,
  kpis: (sessionId: string) =>
    ['paper-trading', 'session', sessionId, 'kpis'] as const,
  sectorPerformance: (sessionId: string) =>
    ['paper-trading', 'session', sessionId, 'sector-performance'] as const,
  orderSync: (sessionId: string) =>
    ['paper-trading', 'session', sessionId, 'order-sync'] as const,
  benchmarks: () => ['paper-trading', 'benchmarks'] as const,
  models: () => ['paper-trading', 'models'] as const,
};

/**
 * Invalidate every cache surface a session-level change can affect: the
 * paper-trading queries (session lists, KPIs, value history, comparison, sector
 * performance), the dashboard aggregates (hero tiles, leaderboard, combined
 * equity curve, overview, universe metrics), the portfolio's holdings, its
 * orders, and the AI runs history + run detail. A build/rebalance/close/capital/
 * scope/benchmark/archive change touches these surfaces, so they must refresh
 * together — otherwise some views stay stale until a page reload. The AI-runs prefix is written
 * as a literal to avoid a circular import with `aiPortfolio.ts`.
 */
export function invalidateSessionDependents(queryClient: QueryClient): void {
  queryClient.invalidateQueries({ queryKey: paperTradingKeys.all });
  queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
  queryClient.invalidateQueries({ queryKey: portfolioKeys.all });
  queryClient.invalidateQueries({ queryKey: orderKeys.all });
  queryClient.invalidateQueries({ queryKey: ['ai-portfolio', 'runs'] });
}

/** Fetch paper-trading sessions (most recently updated first) plus the total. */
export async function listSessions(
  params: SessionsListParams = DEFAULT_SESSIONS_PARAMS,
): Promise<PaperTradingSessionListResponse> {
  const query: Record<string, string | number | boolean> = {
    limit: params.limit,
  };
  if (params.status) query.status = params.status;
  if (params.includeArchived) query.include_archived = true;
  if (params.allUsers) query.scope = 'all';
  const { data } = await apiClient.get<PaperTradingSessionListResponse>(
    '/api/v1/paper-trading/sessions',
    { params: query },
  );
  return data;
}

/** Archive a stopped session. Rejects with the axios error (404/409). */
export async function archiveSession(
  sessionId: string,
): Promise<PaperTradingSession> {
  const { data } = await apiClient.post<PaperTradingSession>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/archive`,
    {},
  );
  return data;
}

/** Restore an archived session. Rejects with the axios error (404). */
export async function unarchiveSession(
  sessionId: string,
): Promise<PaperTradingSession> {
  const { data } = await apiClient.post<PaperTradingSession>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/unarchive`,
    {},
  );
  return data;
}

/** Reconcile a session's non-terminal orders; returns counts + refreshed trades. */
export async function reconcileSession(
  sessionId: string,
): Promise<PaperTradeReconcileResult> {
  const { data } = await apiClient.post<PaperTradeReconcileResult>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/reconcile`,
    {},
  );
  return data;
}

/** Fetch a page of a session's trades, most recent first. */
export async function listSessionTrades(
  sessionId: string,
  { limit = 100, offset = 0 }: { limit?: number; offset?: number } = {},
): Promise<PaperTradeListResponse> {
  const { data } = await apiClient.get<PaperTradeListResponse>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/trades`,
    { params: { limit, offset } },
  );
  return data;
}

/** Fetch a page of a session's run history, most recent first. */
export async function listSessionRuns(
  sessionId: string,
  { limit = 50, offset = 0 }: { limit?: number; offset?: number } = {},
): Promise<SessionRunListResponse> {
  const { data } = await apiClient.get<SessionRunListResponse>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/runs`,
    { params: { limit, offset } },
  );
  return data;
}

/** Fetch a page of a session's closed positions, most recently exited first. */
export async function listSessionPositions(
  sessionId: string,
  { limit = 100, offset = 0 }: { limit?: number; offset?: number } = {},
): Promise<ClosedPositionListResponse> {
  const { data } = await apiClient.get<ClosedPositionListResponse>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/positions`,
    { params: { limit, offset } },
  );
  return data;
}

/** Fetch a session's daily value snapshots, oldest date first. */
export async function listSessionValueHistory(
  sessionId: string,
): Promise<SessionValueHistoryResponse> {
  const { data } = await apiClient.get<SessionValueHistoryResponse>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/value-history`,
  );
  return data;
}

/**
 * Fetch every non-archived session with its ordered value points, for the
 * multi-session comparison chart (one call instead of N per-session requests).
 */
export async function listSessionsValueComparison(): Promise<SessionValueComparisonResponse> {
  const { data } = await apiClient.get<SessionValueComparisonResponse>(
    '/api/v1/paper-trading/sessions/value-history-comparison',
  );
  return data;
}

/** Fetch a session's live performance KPIs (value marked to market on load). */
export async function getSessionKpis(
  sessionId: string,
): Promise<PaperTradingSessionKpis> {
  const { data } = await apiClient.get<PaperTradingSessionKpis>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/kpis`,
  );
  return data;
}

/** Fetch a session's P&L attributed by sector and category (marked to market). */
export async function getSessionSectorPerformance(
  sessionId: string,
): Promise<SessionSectorPerformance> {
  const { data } = await apiClient.get<SessionSectorPerformance>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/sector-performance`,
  );
  return data;
}

/** Fetch the fixed benchmark catalog (`[{id, name}]`). */
export async function listBenchmarks(): Promise<BenchmarkCatalogEntry[]> {
  const { data } = await apiClient.get<BenchmarkCatalogEntry[]>(
    '/api/v1/paper-trading/benchmarks',
  );
  return data;
}

/** Fetch the fixed AI model catalog (`[{id, name}]`). */
export async function listModels(): Promise<ModelCatalogEntry[]> {
  const { data } = await apiClient.get<ModelCatalogEntry[]>(
    '/api/v1/paper-trading/models',
  );
  return data;
}

/** Switch a session's benchmark; returns the updated session. */
export async function changeSessionBenchmark(
  sessionId: string,
  benchmark: string,
): Promise<PaperTradingSession> {
  const { data } = await apiClient.put<PaperTradingSession>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/benchmark`,
    { benchmark },
  );
  return data;
}

/** Change a session's churn-control opt-in and rule values; returns the updated session. */
export async function changeSessionChurnControl(
  sessionId: string,
  change: SessionChurnControlChange,
): Promise<PaperTradingSession> {
  const { data } = await apiClient.put<PaperTradingSession>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/churn-control`,
    change,
  );
  return data;
}

/** Change a session's AI model; returns the updated session. */
export async function changeSessionModel(
  sessionId: string,
  model: string,
): Promise<PaperTradingSession> {
  const { data } = await apiClient.put<PaperTradingSession>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/model`,
    { model },
  );
  return data;
}

/** Move every one of the caller's active sessions on `fromModel` to `toModel`. */
export async function migrateModels(
  fromModel: string,
  toModel: string,
): Promise<ModelMigrateResponse> {
  const { data } = await apiClient.post<ModelMigrateResponse>(
    '/api/v1/paper-trading/models/migrate',
    { from_model: fromModel, to_model: toModel },
  );
  return data;
}

/** Change a session's asset scope; returns the updated session. */
export async function changeSessionScope(
  sessionId: string,
  assetTypes: 'stocks' | 'crypto' | 'both',
): Promise<PaperTradingSession> {
  const { data } = await apiClient.put<PaperTradingSession>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/scope`,
    { asset_types: assetTypes },
  );
  return data;
}

/** Increase a session's capital by `amount`; returns the updated session. */
export async function changeSessionCapital(
  sessionId: string,
  amount: number,
): Promise<PaperTradingSession> {
  const { data } = await apiClient.post<PaperTradingSession>(
    `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/capital`,
    { amount },
  );
  return data;
}

/** React Query hook listing paper-trading sessions. */
export function useSessions(
  params: SessionsListParams = DEFAULT_SESSIONS_PARAMS,
) {
  return useQuery<PaperTradingSessionListResponse>({
    queryKey: paperTradingKeys.sessions(params),
    queryFn: () => listSessions(params),
    // Live-refresh the marked-to-market triple (current value / realised /
    // unrealised) ~every 30s. Pauses in the background (TanStack default
    // refetchIntervalInBackground: false).
    refetchInterval: 30_000,
  });
}

/** React Query hook fetching one page of a session's trades. */
export function useSessionTrades(
  sessionId: string,
  { limit, offset = 0 }: { limit?: number; offset?: number } = {},
) {
  return useQuery<PaperTradeListResponse>({
    queryKey: paperTradingKeys.trades(sessionId, offset),
    queryFn: () => listSessionTrades(sessionId, { limit, offset }),
    enabled: sessionId.length > 0,
  });
}

/** React Query hook fetching one page of a session's run history. */
export function useSessionRuns(
  sessionId: string,
  { limit, offset = 0 }: { limit?: number; offset?: number } = {},
) {
  return useQuery<SessionRunListResponse>({
    queryKey: paperTradingKeys.runs(sessionId, offset),
    queryFn: () => listSessionRuns(sessionId, { limit, offset }),
    enabled: sessionId.length > 0,
  });
}

/** React Query hook fetching one page of a session's closed positions. */
export function useSessionPositions(
  sessionId: string,
  { limit, offset = 0 }: { limit?: number; offset?: number } = {},
) {
  return useQuery<ClosedPositionListResponse>({
    queryKey: paperTradingKeys.positions(sessionId, offset),
    queryFn: () => listSessionPositions(sessionId, { limit, offset }),
    enabled: sessionId.length > 0,
  });
}

/** React Query hook fetching a session's daily value history. */
export function useSessionValueHistory(sessionId: string) {
  return useQuery<SessionValueHistoryResponse>({
    queryKey: paperTradingKeys.valueHistory(sessionId),
    queryFn: () => listSessionValueHistory(sessionId),
    enabled: sessionId.length > 0,
  });
}

/**
 * React Query hook fetching the multi-session comparison value history. Does not
 * poll — the comparison is a snapshot-driven overview, refreshed on invalidation.
 */
export function useSessionsValueComparison() {
  return useQuery<SessionValueComparisonResponse>({
    queryKey: paperTradingKeys.valueComparison(),
    queryFn: () => listSessionsValueComparison(),
  });
}

/** React Query hook fetching a session's live performance KPIs. */
export function useSessionKpis(sessionId: string) {
  return useQuery<PaperTradingSessionKpis>({
    queryKey: paperTradingKeys.kpis(sessionId),
    queryFn: () => getSessionKpis(sessionId),
    enabled: sessionId.length > 0,
    // Live-refresh the detail KPI triple ~every 30s. Pauses in the background
    // (TanStack default refetchIntervalInBackground: false).
    refetchInterval: 30_000,
  });
}

/** React Query hook fetching a session's sector/category P&L attribution. */
export function useSessionSectorPerformance(sessionId: string) {
  return useQuery<SessionSectorPerformance>({
    queryKey: paperTradingKeys.sectorPerformance(sessionId),
    queryFn: () => getSessionSectorPerformance(sessionId),
    enabled: sessionId.length > 0,
  });
}

/** React Query hook fetching the fixed benchmark catalog. */
export function useBenchmarks() {
  return useQuery<BenchmarkCatalogEntry[]>({
    queryKey: paperTradingKeys.benchmarks(),
    queryFn: () => listBenchmarks(),
  });
}

/** React Query hook fetching the fixed AI model catalog. */
export function useModels() {
  return useQuery<ModelCatalogEntry[]>({
    queryKey: paperTradingKeys.models(),
    queryFn: () => listModels(),
  });
}

/**
 * Mutation switching a session's benchmark. On success it invalidates the
 * session's own query, its KPIs, and its value-history so the benchmark figures
 * (return, excess return, chart overlay) refresh against the new series.
 */
export function useChangeSessionBenchmark(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<PaperTradingSession, unknown, string>({
    mutationFn: (benchmark: string) =>
      changeSessionBenchmark(sessionId, benchmark),
    onSuccess: () => {
      // KPIs and value-history are children of `paperTradingKeys.all`, so the
      // shared helper already refreshes the benchmark figures and chart overlay.
      invalidateSessionDependents(queryClient);
    },
  });
}

/** Mutation changing a session's churn control; refreshes the session. */
export function useChangeSessionChurnControl(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<PaperTradingSession, unknown, SessionChurnControlChange>({
    mutationFn: (change: SessionChurnControlChange) =>
      changeSessionChurnControl(sessionId, change),
    onSuccess: () => invalidateSessionDependents(queryClient),
  });
}

/** Mutation changing a session's AI model; refreshes the session and the dashboard health. */
export function useChangeSessionModel(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<PaperTradingSession, unknown, string>({
    mutationFn: (model: string) => changeSessionModel(sessionId, model),
    onSuccess: () => invalidateSessionDependents(queryClient),
  });
}

/** Mutation migrating all sessions off one model; refreshes sessions and the dashboard. */
export function useMigrateModels() {
  const queryClient = useQueryClient();
  return useMutation<
    ModelMigrateResponse,
    unknown,
    { fromModel: string; toModel: string }
  >({
    mutationFn: ({ fromModel, toModel }) => migrateModels(fromModel, toModel),
    onSuccess: () => {
      invalidateSessionDependents(queryClient);
      queryClient.invalidateQueries({ queryKey: ['orchestrators'] });
    },
  });
}

/**
 * Mutation changing a session's asset scope. On success it invalidates the
 * session's own query, its KPIs, and its value-history so a narrowing that
 * liquidated out-of-scope holdings is reflected in the figures and chart.
 */
export function useChangeSessionScope(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<PaperTradingSession, unknown, 'stocks' | 'crypto' | 'both'>({
    mutationFn: (assetTypes: 'stocks' | 'crypto' | 'both') =>
      changeSessionScope(sessionId, assetTypes),
    onSuccess: () => {
      // A narrowing that liquidated out-of-scope holdings changes the session
      // figures, chart, composition, and dashboard equity — all covered here.
      invalidateSessionDependents(queryClient);
    },
  });
}

/**
 * Mutation increasing a session's capital. On success it invalidates the
 * session's own query, its KPIs, and its value-history so the raised capital
 * (and the added investable cash) is reflected in the figures and chart.
 */
export function useIncreaseSessionCapital(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<PaperTradingSession, unknown, number>({
    mutationFn: (amount: number) => changeSessionCapital(sessionId, amount),
    onSuccess: () => {
      // Raised capital and added investable cash change the session figures,
      // chart, and dashboard aggregates — all covered by the shared helper.
      invalidateSessionDependents(queryClient);
    },
  });
}

/**
 * Reconcile a session's orders on mount, then poll every {@link POLL_INTERVAL_MS}
 * until every returned trade reaches a terminal status. Each reconcile that
 * updates at least one trade invalidates the session's trades, positions, and
 * value-history queries so their panels reflect the new fills. Disabled while
 * `sessionId` is empty.
 */
export function useSessionOrderSync(sessionId: string) {
  const queryClient = useQueryClient();
  const query = useQuery<PaperTradeReconcileResult>({
    queryKey: paperTradingKeys.orderSync(sessionId),
    queryFn: () => reconcileSession(sessionId),
    enabled: sessionId.length > 0,
    refetchInterval: (q) => {
      const trades = q.state.data?.trades;
      if (trades === undefined) return POLL_INTERVAL_MS;
      const anyOpen = trades.some(
        (trade) => !isTerminalOrderStatus(trade.order_status),
      );
      return anyOpen ? POLL_INTERVAL_MS : false;
    },
  });

  const reconciled = query.data?.trades_reconciled;
  const updatedAt = query.dataUpdatedAt;
  useEffect(() => {
    if (!reconciled) return;
    queryClient.invalidateQueries({
      queryKey: paperTradingKeys.tradesPrefix(sessionId),
    });
    queryClient.invalidateQueries({
      queryKey: paperTradingKeys.positionsPrefix(sessionId),
    });
    queryClient.invalidateQueries({
      queryKey: paperTradingKeys.valueHistory(sessionId),
    });
    // New fills change the session's value, so the dashboard equity curve and
    // hero/leaderboard tiles that aggregate it must refresh too.
    queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
  }, [reconciled, updatedAt, queryClient, sessionId]);

  return query;
}

/** Mutation archiving a session; refreshes the session and dashboard views. */
export function useArchiveSession() {
  const queryClient = useQueryClient();
  return useMutation<PaperTradingSession, unknown, string>({
    mutationFn: (sessionId: string) => archiveSession(sessionId),
    onSuccess: () => {
      // Archiving removes the session from the lists and the dashboard leaderboard.
      invalidateSessionDependents(queryClient);
    },
  });
}

/** Mutation unarchiving a session; refreshes the session and dashboard views. */
export function useUnarchiveSession() {
  const queryClient = useQueryClient();
  return useMutation<PaperTradingSession, unknown, string>({
    mutationFn: (sessionId: string) => unarchiveSession(sessionId),
    onSuccess: () => {
      // Unarchiving brings the session back into the lists and the leaderboard.
      invalidateSessionDependents(queryClient);
    },
  });
}
