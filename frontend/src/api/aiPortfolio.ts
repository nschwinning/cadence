import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { UseMutationResult } from '@tanstack/react-query';
import { apiClient } from './client';
import { invalidateSessionDependents } from './paperTrading';
import type {
  AIEventStatus,
  AIEventType,
  AIPortfolioBuildRequest,
  AIPortfolioBuildResponse,
  AIPortfolioEvent,
  AIPortfolioEventListResponse,
  AIPortfolioRunDetail,
  AIPortfolioRunListResponse,
  AIRebalanceResponse,
  CloseReadiness,
  RulesPortfolioBuildRequest,
} from '../types/api';

/** Optional filters for the AI runs history list. */
export interface AIRunsQuery {
  eventType?: AIEventType;
  status?: AIEventStatus;
  limit?: number;
  offset?: number;
  /** Admins only: every user's runs instead of their own. */
  allUsers?: boolean;
}

/** How often (ms) to poll an in-progress build/rebalance event. */
const POLL_INTERVAL_MS = 1500;

/**
 * Client timeout for a close. The server may wait up to 30 s for sell fills on
 * top of reconcile/quotes/submissions, so the shared default would report a
 * close as failed while it is still completing.
 */
export const CLOSE_REQUEST_TIMEOUT_MS = 90_000;

/** How often (ms) to recheck whether a session can be closed right now. */
const CLOSE_READINESS_REFETCH_MS = 60_000;

/**
 * Whether an AI event has reached a terminal status. Terminal events no longer
 * change, so pollers stop once this returns true. Mirrors the backend
 * `TERMINAL_STATUSES` set (`succeeded`/`partial`/`failed`/`skipped`).
 */
export function isTerminalEventStatus(status: AIEventStatus): boolean {
  return (
    status === 'succeeded' ||
    status === 'partial' ||
    status === 'failed' ||
    status === 'skipped'
  );
}

/** Typed query keys for AI-portfolio queries. */
export const aiPortfolioKeys = {
  all: ['ai-portfolio'] as const,
  buildStatus: (eventId: string) =>
    ['ai-portfolio', 'build-status', eventId] as const,
  sessionEventsPrefix: (sessionId: string) =>
    ['ai-portfolio', 'session', sessionId, 'events'] as const,
  sessionEvents: (sessionId: string, offset = 0) =>
    ['ai-portfolio', 'session', sessionId, 'events', offset] as const,
  runs: (query: AIRunsQuery) => ['ai-portfolio', 'runs', query] as const,
  runDetail: (eventId: string) =>
    ['ai-portfolio', 'runs', 'detail', eventId] as const,
  closeReadiness: (sessionId: string) =>
    ['ai-portfolio', 'session', sessionId, 'close-readiness'] as const,
};

/**
 * Queue an AI portfolio build. Resolves to the accepted (202) event id + status;
 * rejects with the axios error (status 422 validation failure) so callers can
 * surface a specific message.
 */
export async function buildAIPortfolio(
  body: AIPortfolioBuildRequest,
): Promise<AIPortfolioBuildResponse> {
  const { data } = await apiClient.post<AIPortfolioBuildResponse>(
    '/api/v1/ai-portfolio/build',
    body,
  );
  return data;
}

/** Queue the build of a rules-based portfolio; its progress is read like that of an AI build. */
export async function buildRulesPortfolio(
  body: RulesPortfolioBuildRequest,
): Promise<AIPortfolioBuildResponse> {
  const { data } = await apiClient.post<AIPortfolioBuildResponse>(
    '/api/v1/portfolios/rules',
    body,
  );
  return data;
}

/**
 * Fetch a build/rebalance event's current status by event id. Rejects with the
 * axios error (404 unknown event) so callers can surface a specific message.
 */
export async function getBuildStatus(
  eventId: string,
): Promise<AIPortfolioEvent> {
  const { data } = await apiClient.get<AIPortfolioEvent>(
    `/api/v1/ai-portfolio/build/status/${encodeURIComponent(eventId)}`,
  );
  return data;
}

/**
 * Trigger an AI rebalance for a session. Resolves to the event id + status +
 * whether it was newly started; rejects with the axios error (404 unknown / 409
 * not eligible) so callers can surface a specific message.
 */
export async function rebalanceSession(
  sessionId: string,
): Promise<AIRebalanceResponse> {
  const { data } = await apiClient.post<AIRebalanceResponse>(
    `/api/v1/ai-portfolio/sessions/${encodeURIComponent(sessionId)}/rebalance`,
    {},
  );
  return data;
}

/**
 * Close a session: liquidate all its open positions and stop it. Resolves to the
 * resulting `close` run (event + liquidation trades + closed positions); rejects
 * with the axios error (404 unknown / 409 not eligible) so callers can surface a
 * specific message.
 */
export async function closeSession(
  sessionId: string,
): Promise<AIPortfolioRunDetail> {
  const { data } = await apiClient.post<AIPortfolioRunDetail>(
    `/api/v1/ai-portfolio/sessions/${encodeURIComponent(sessionId)}/close`,
    {},
    { timeout: CLOSE_REQUEST_TIMEOUT_MS },
  );
  return data;
}

/** Fetch whether a session can be closed right now (market open / holds stocks). */
export async function fetchCloseReadiness(
  sessionId: string,
): Promise<CloseReadiness> {
  const { data } = await apiClient.get<CloseReadiness>(
    `/api/v1/ai-portfolio/sessions/${encodeURIComponent(sessionId)}/close-readiness`,
  );
  return data;
}

/** Fetch a page of a session's AI events (build + rebalances), newest first. */
export async function listSessionEvents(
  sessionId: string,
  { limit = 20, offset = 0 }: { limit?: number; offset?: number } = {},
): Promise<AIPortfolioEventListResponse> {
  const { data } = await apiClient.get<AIPortfolioEventListResponse>(
    `/api/v1/ai-portfolio/sessions/${encodeURIComponent(sessionId)}/events`,
    { params: { limit, offset } },
  );
  return data;
}

/** Fetch a page of AI runs (build + rebalance events), newest first. */
export async function listAIRuns(
  query: AIRunsQuery = {},
): Promise<AIPortfolioRunListResponse> {
  const { data } = await apiClient.get<AIPortfolioRunListResponse>(
    '/api/v1/ai-portfolio/runs',
    {
      params: {
        event_type: query.eventType,
        status: query.status,
        limit: query.limit,
        offset: query.offset,
        scope: query.allUsers ? 'all' : undefined,
      },
    },
  );
  return data;
}

/**
 * Fetch one AI run with the trades it opened and positions it closed. Rejects
 * with the axios error (404 unknown event) so callers can surface a message.
 */
export async function getAIRunDetail(
  eventId: string,
): Promise<AIPortfolioRunDetail> {
  const { data } = await apiClient.get<AIPortfolioRunDetail>(
    `/api/v1/ai-portfolio/runs/${encodeURIComponent(eventId)}`,
  );
  return data;
}

/** Mutation queuing an AI portfolio build. */
export function useBuildAIPortfolio() {
  return useMutation<
    AIPortfolioBuildResponse,
    unknown,
    AIPortfolioBuildRequest
  >({
    mutationFn: buildAIPortfolio,
  });
}

/** Mutation queuing the build of a rules-based portfolio. */
export function useBuildRulesPortfolio(): UseMutationResult<
  AIPortfolioBuildResponse,
  unknown,
  RulesPortfolioBuildRequest
> {
  return useMutation({ mutationFn: buildRulesPortfolio });
}

/** Mutation triggering a per-session AI rebalance; invalidates the events list. */
export function useRebalanceSession(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<AIRebalanceResponse, unknown, void>({
    mutationFn: () => rebalanceSession(sessionId),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: aiPortfolioKeys.sessionEventsPrefix(sessionId),
      });
      // Only queued so far; `useRebalanceAction` refreshes again once the run ends.
      invalidateSessionDependents(queryClient);
    },
  });
}

/**
 * Mutation closing a session (liquidate all positions + stop). Invalidates the
 * session's events, the runs history, and the paper-trading queries so the now
 * stopped session and its closed positions reflect immediately.
 */
export function useCloseSession(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<AIPortfolioRunDetail, unknown, void>({
    mutationFn: () => closeSession(sessionId),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: aiPortfolioKeys.sessionEventsPrefix(sessionId),
      });
      queryClient.invalidateQueries({ queryKey: aiPortfolioKeys.all });
      queryClient.invalidateQueries({
        queryKey: aiPortfolioKeys.closeReadiness(sessionId),
      });
      // Closing stops the session and liquidates it, which also moves the
      // dashboard leaderboard/equity curve — refresh every dependent view.
      invalidateSessionDependents(queryClient);
    },
  });
}

/**
 * React Query hook reading a session's close readiness, rechecked every minute
 * so the close control re-enables once the market opens.
 */
export function useCloseReadiness(sessionId: string, enabled: boolean) {
  return useQuery<CloseReadiness>({
    queryKey: aiPortfolioKeys.closeReadiness(sessionId),
    queryFn: () => fetchCloseReadiness(sessionId),
    enabled: enabled && sessionId.length > 0,
    refetchInterval: CLOSE_READINESS_REFETCH_MS,
  });
}

/**
 * React Query hook fetching a build/rebalance event by id, polling every
 * {@link POLL_INTERVAL_MS} while non-terminal and stopping once it reaches a
 * terminal status. Disabled while `eventId` is null.
 */
export function useBuildStatus(eventId: string | null) {
  return useQuery<AIPortfolioEvent>({
    queryKey: aiPortfolioKeys.buildStatus(eventId ?? ''),
    queryFn: () => getBuildStatus(eventId as string),
    enabled: typeof eventId === 'string' && eventId.length > 0,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === undefined || isTerminalEventStatus(status)) {
        return false;
      }
      return POLL_INTERVAL_MS;
    },
  });
}

/**
 * React Query hook listing one page of a session's AI events. The `offset` is
 * part of the query key so paging refetches, while the mutations below invalidate
 * by the session-scoped events prefix so the currently-viewed page refreshes.
 */
export function useSessionEvents(
  sessionId: string,
  { limit, offset = 0 }: { limit?: number; offset?: number } = {},
) {
  return useQuery<AIPortfolioEventListResponse>({
    queryKey: aiPortfolioKeys.sessionEvents(sessionId, offset),
    queryFn: () => listSessionEvents(sessionId, { limit, offset }),
    enabled: sessionId.length > 0,
  });
}

/** React Query hook listing AI runs across all sessions, newest first. */
export function useAIRuns(
  query: AIRunsQuery = {},
  { enabled = true }: { readonly enabled?: boolean } = {},
) {
  return useQuery<AIPortfolioRunListResponse>({
    queryKey: aiPortfolioKeys.runs(query),
    queryFn: () => listAIRuns(query),
    enabled,
  });
}

/** React Query hook fetching one AI run's detail; disabled while `eventId` is null. */
export function useAIRunDetail(eventId: string | null) {
  return useQuery<AIPortfolioRunDetail>({
    queryKey: aiPortfolioKeys.runDetail(eventId ?? ''),
    queryFn: () => getAIRunDetail(eventId as string),
    enabled: typeof eventId === 'string' && eventId.length > 0,
  });
}
