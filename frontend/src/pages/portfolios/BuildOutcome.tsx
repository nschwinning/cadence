import { useEffect, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { isTerminalEventStatus, useBuildStatus } from '../../api/aiPortfolio';
import { invalidateSessionDependents } from '../../api/paperTrading';
import type { AIEventStatus } from '../../types/api';

/** Presentation per terminal event status. */
const TERMINAL_META: Record<
  Exclude<AIEventStatus, 'queued' | 'running'>,
  { label: string; className: string }
> = {
  succeeded: {
    label: 'Build succeeded',
    className: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  },
  partial: {
    label: 'Build partially succeeded',
    className: 'border-amber-200 bg-amber-50 text-amber-800',
  },
  skipped: {
    label: 'Build skipped (market closed)',
    className: 'border-slate-200 bg-slate-50 text-slate-700',
  },
  failed: {
    label: 'Build failed',
    className: 'border-red-300 bg-red-50 text-red-800',
  },
};

/** Human-readable labels for the in-flight event status badge. */
const STATUS_LABELS: Record<AIEventStatus, string> = {
  queued: 'Queued',
  running: 'Running',
  succeeded: 'Succeeded',
  partial: 'Partial',
  skipped: 'Skipped',
  failed: 'Failed',
};

/** Follows a queued build until it has ended, then shows how it ended. */
export function BuildOutcome({ eventId, onReset }: { eventId: string; onReset: () => void }) {
  const queryClient = useQueryClient();
  const { data: event } = useBuildStatus(eventId);
  const status = event?.status ?? 'queued';
  const terminal = isTerminalEventStatus(status);

  // Refresh portfolios + sessions once the build reaches a terminal state.
  const settledEventId = useRef<string | null>(null);
  useEffect(() => {
    if (terminal && settledEventId.current !== eventId) {
      settledEventId.current = eventId;
      // A new session shows up in the sessions list, the runs history and the
      // dashboard tiles/leaderboard — refresh every session-dependent view.
      invalidateSessionDependents(queryClient);
    }
  }, [eventId, terminal, queryClient]);

  if (!event || status === 'queued' || status === 'running') {
    return (
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="mt-4 flex flex-col gap-3"
      >
        <span className="flex items-center gap-2 text-sm font-medium text-slate-600">
          <span
            aria-hidden="true"
            className="h-3.5 w-3.5 rounded-full border-2 border-slate-300 border-t-emerald-500 motion-safe:animate-spin"
          />
          Building portfolio…
        </span>
        <span className="inline-flex w-fit items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
          Status: {STATUS_LABELS[status]}
        </span>
        <p className="text-xs text-slate-500">
          Creating your portfolio and enrolling it in automatic rebalancing.
          This updates automatically.
        </p>
      </div>
    );
  }

  return (
    <div className="mt-4 flex flex-col gap-4">
      <div
        role="alert"
        className={`rounded border px-3 py-2 text-sm ${TERMINAL_META[status].className}`}
      >
        <p className="font-semibold">{TERMINAL_META[status].label}</p>
        {event.error && (
          <p className="mt-1 whitespace-pre-wrap break-words">
            {event.error}
          </p>
        )}
        {/*
          A build places no opening trades — it creates the portfolio and
          enrolls it, then its first daily rebalance produces the opening
          allocation. So we set that expectation rather than implying any
          trades happened (no "N orders placed" summary).
        */}
        {status === 'succeeded' && (
          <p className="mt-1">
            Your portfolio is enrolled in automatic rebalancing and starts
            empty (holding cash). It will be allocated on its next rebalance.
          </p>
        )}
      </div>
      <div className="flex justify-end">
        <button
          type="button"
          onClick={onReset}
          className="rounded border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-1"
        >
          Build another
        </button>
      </div>
    </div>
  );
}
