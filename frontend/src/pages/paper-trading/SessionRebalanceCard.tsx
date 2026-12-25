import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import {
  aiPortfolioKeys,
  isTerminalEventStatus,
  useBuildStatus,
  useRebalanceSession,
} from '../../api/aiPortfolio';
import { invalidateSessionDependents } from '../../api/paperTrading';
import type {
  AIEventStatus,
  AIRebalanceResultPayload,
  AITargetAllocation,
} from '../../types/api';

/** Format a fractional confidence/allocation (0–1) as a percentage string. */
function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

/**
 * Narrow a raw event `result_payload` to the rebalance shape. Returns null when
 * the payload is missing or does not carry target allocations, so the UI can
 * fall back gracefully.
 */
function parseRebalanceResult(
  payload: Record<string, unknown> | null | undefined,
): AIRebalanceResultPayload | null {
  if (!payload || !Array.isArray(payload.target_allocations)) return null;
  return payload as unknown as AIRebalanceResultPayload;
}

/** Presentation per terminal event status. */
const TERMINAL_META: Record<
  Exclude<AIEventStatus, 'queued' | 'running'>,
  { label: string; className: string }
> = {
  succeeded: {
    label: 'Rebalance succeeded',
    className: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  },
  partial: {
    label: 'Rebalance partially succeeded',
    className: 'border-amber-200 bg-amber-50 text-amber-800',
  },
  skipped: {
    label: 'Rebalance skipped (market closed)',
    className: 'border-slate-200 bg-slate-50 text-slate-700',
  },
  failed: {
    label: 'Rebalance failed',
    className: 'border-red-300 bg-red-50 text-red-800',
  },
};

/** Map an axios error from the rebalance endpoint to a user-facing message. */
function rebalanceErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    switch (error.response?.status) {
      case 404:
        return 'Session not found.';
      case 409:
        return 'This session is not eligible for rebalancing (must be an active AI-managed session).';
      default:
        break;
    }
  }
  return 'Could not trigger a rebalance. Please try again.';
}

/** Render the AI's evaluation summary, health, and new target allocations. */
function RebalanceResult({
  result,
}: {
  result: AIRebalanceResultPayload | null;
}) {
  if (!result) return null;
  return (
    <div className="mt-3 flex flex-col gap-3 border-t border-black/10 pt-3">
      {result.evaluation_summary && (
        <p className="whitespace-pre-wrap break-words">
          {result.evaluation_summary}
        </p>
      )}
      {result.portfolio_health && (
        <p>
          <span className="font-semibold">Portfolio health:</span>{' '}
          {result.portfolio_health}
        </p>
      )}
      {result.target_allocations.length > 0 && (
        <div>
          <p className="mb-1 font-semibold">Target allocations</p>
          <ul className="flex flex-col gap-1">
            {result.target_allocations.map((a: AITargetAllocation) => (
              <li
                key={a.ticker}
                className="flex items-baseline justify-between gap-3"
              >
                <span className="font-medium">
                  {a.ticker}
                  {a.company_name ? (
                    <span className="font-normal opacity-70">
                      {' '}
                      · {a.company_name}
                    </span>
                  ) : null}
                </span>
                <span className="tabular-nums font-medium">
                  {pct(a.allocation_pct)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/**
 * State + handlers for the rebalance action, shared between the header button
 * (upper-right corner) and the full-width feedback rendered below it. Call once
 * per session and pass the result to {@link RebalanceButton} and
 * {@link RebalanceFeedback} so both read the same live status.
 */
export function useRebalanceAction(sessionId: string) {
  const queryClient = useQueryClient();
  const rebalance = useRebalanceSession(sessionId);
  const [eventId, setEventId] = useState<string | null>(null);

  const statusQuery = useBuildStatus(eventId);
  const event = statusQuery.data;
  const status = event?.status;
  const terminal = status ? isTerminalEventStatus(status) : false;
  const running = eventId !== null && !terminal;
  const busy = rebalance.isPending || running;

  // Trades, holdings and values only change while the run executes, so refresh when it ends.
  useEffect(() => {
    if (!terminal) return;
    void queryClient.invalidateQueries({
      queryKey: aiPortfolioKeys.sessionEventsPrefix(sessionId),
    });
    invalidateSessionDependents(queryClient);
  }, [terminal, eventId, sessionId, queryClient]);

  const handleRebalance = () => {
    rebalance.mutate(undefined, {
      onSuccess: (res) => setEventId(res.event_id),
    });
  };

  const showResult =
    eventId !== null &&
    terminal &&
    Boolean(event) &&
    status !== undefined &&
    status !== 'queued' &&
    status !== 'running';
  const hasFeedback = rebalance.isError || running || showResult;

  return {
    rebalance,
    eventId,
    event,
    status,
    running,
    busy,
    showResult,
    hasFeedback,
    handleRebalance,
  };
}

export type RebalanceAction = ReturnType<typeof useRebalanceAction>;

/** The "Rebalance now" trigger, sized to sit in the session header's corner. */
export function RebalanceButton({ action }: { action: RebalanceAction }) {
  const { busy, handleRebalance } = action;
  return (
    <button
      type="button"
      onClick={handleRebalance}
      disabled={busy}
      aria-busy={busy}
      className="rounded bg-emerald-500 px-4 py-2 font-medium text-white hover:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {busy ? 'Rebalancing…' : 'Rebalance now'}
    </button>
  );
}

/** Error / in-progress / terminal-result feedback for a triggered rebalance. */
export function RebalanceFeedback({ action }: { action: RebalanceAction }) {
  const { rebalance, event, status, running, showResult } = action;
  return (
    <>
      {rebalance.isError && (
        <p
          role="alert"
          className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {rebalanceErrorMessage(rebalance.error)}
        </p>
      )}

      {running && (
        <div
          role="status"
          aria-live="polite"
          aria-atomic="true"
          className="flex items-center gap-2 text-sm font-medium text-slate-600"
        >
          <span
            aria-hidden="true"
            className="h-3.5 w-3.5 rounded-full border-2 border-slate-300 border-t-emerald-500 motion-safe:animate-spin"
          />
          <span>
            {rebalance.data && !rebalance.data.started
              ? 'A rebalance was already in progress — following it…'
              : 'Rebalance in progress…'}{' '}
            <span className="inline-flex items-center rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
              {status ?? 'queued'}
            </span>
          </span>
        </div>
      )}

      {showResult && event && status && status !== 'queued' && status !== 'running' && (
        <div
          role="alert"
          className={`rounded border px-3 py-2 text-sm ${TERMINAL_META[status].className}`}
        >
          <p className="font-semibold">{TERMINAL_META[status].label}</p>
          {event.error && (
            <p className="mt-1 whitespace-pre-wrap break-words">{event.error}</p>
          )}
          {event.actions_taken && event.actions_taken.length > 0 && (
            <p className="mt-1">
              {event.actions_taken.length} order
              {event.actions_taken.length === 1 ? '' : 's'} placed.
            </p>
          )}
          <RebalanceResult result={parseRebalanceResult(event.result_payload)} />
        </div>
      )}
    </>
  );
}
