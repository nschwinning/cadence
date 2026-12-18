import { useState } from 'react';
import axios from 'axios';
import { Link } from 'react-router-dom';
import { useCloseReadiness, useCloseSession } from '../../api/aiPortfolio';
import type { AIPortfolioRunDetail } from '../../types/api';
import { formatCurrency } from '../../lib/format';

/** Shown while the market is closed and the portfolio holds stocks. */
const MARKET_CLOSED_HINT =
  'Market closed — this portfolio holds stocks; close it during market hours';

/** Map an axios error from the close endpoint to a user-facing message. */
function closeErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    if (error.code === 'ECONNABORTED') {
      return 'The close is taking longer than expected — it may still complete; refresh the page to check its status.';
    }
    switch (error.response?.status) {
      case 404:
        return 'Session not found.';
      case 409: {
        const detail = (error.response.data as { detail?: unknown } | undefined)
          ?.detail;
        return typeof detail === 'string' && detail
          ? detail
          : 'This session cannot be closed (must be an active AI-managed session with no rebalance in progress).';
      }
      default:
        break;
    }
  }
  return 'Could not close the portfolio. Please try again.';
}

/** The outcome summary shown after a successful close. */
function CloseResult({ result }: { result: AIPortfolioRunDetail }) {
  const closedCount = result.closed_positions.length;
  const realized = result.closed_positions.reduce(
    (sum, p) => sum + p.realized_pnl,
    0,
  );
  const skipped = (result.event.actions_taken ?? []).filter(
    (a) => a.executed === false,
  ).length;

  return (
    <div
      role="alert"
      className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
    >
      <p className="font-semibold">Portfolio closed</p>
      <p className="mt-1">
        {closedCount} position{closedCount === 1 ? '' : 's'} liquidated · realized
        P&amp;L {formatCurrency(realized)}
        {skipped > 0
          ? ` · ${skipped} order${skipped === 1 ? '' : 's'} could not be closed`
          : ''}
        .
      </p>
      <Link
        to={`/runs/${result.event.id}`}
        className="mt-1 inline-block font-medium text-emerald-700 underline hover:text-emerald-800"
      >
        View the close run
      </Link>
    </div>
  );
}

/**
 * State + handlers for the close action, shared between the header button
 * (upper-right corner) and the full-width feedback (confirm dialog, errors,
 * liquidation summary) rendered below it. Call once per session and pass the
 * result to {@link CloseButton} and {@link CloseFeedback}.
 */
export function useCloseAction(sessionId: string, status: string | undefined) {
  const close = useCloseSession(sessionId);
  const [confirming, setConfirming] = useState(false);
  const isActive = status === 'active';
  const done = close.isSuccess;
  const readiness = useCloseReadiness(sessionId, isActive && !done);
  // Only a definite "no" blocks; while loading/errored the server decides.
  const marketBlocked = isActive && readiness.data?.can_close_now === false;

  const handleConfirm = () => {
    close.mutate(undefined, { onSuccess: () => setConfirming(false) });
  };

  // The trigger is hidden once the user is confirming or the close is done.
  const canTrigger = !confirming && !done;
  const hasFeedback =
    (!isActive && !done) ||
    (marketBlocked && !confirming && !done) ||
    confirming ||
    close.isError ||
    (done && Boolean(close.data));

  return {
    close,
    status,
    confirming,
    setConfirming,
    isActive,
    done,
    marketBlocked,
    canTrigger,
    hasFeedback,
    handleConfirm,
  };
}

export type CloseAction = ReturnType<typeof useCloseAction>;

/** The "Close portfolio" trigger, sized to sit in the session header's corner. */
export function CloseButton({ action }: { action: CloseAction }) {
  const { close, isActive, marketBlocked, canTrigger, setConfirming } = action;
  if (!canTrigger) return null;
  return (
    <button
      type="button"
      onClick={() => setConfirming(true)}
      disabled={!isActive || marketBlocked || close.isPending}
      title={marketBlocked ? MARKET_CLOSED_HINT : undefined}
      className="rounded border border-red-300 bg-white px-4 py-2 font-medium text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
    >
      Close portfolio
    </button>
  );
}

/** Not-active note, confirm dialog, error, and liquidation summary. */
export function CloseFeedback({ action }: { action: CloseAction }) {
  const {
    close,
    status,
    confirming,
    setConfirming,
    isActive,
    done,
    marketBlocked,
    handleConfirm,
  } = action;
  return (
    <>
      {!isActive && !done && (
        <p className="text-sm text-slate-500">
          Only an active portfolio can be closed
          {status ? ` (this one is ${status})` : ''}.
        </p>
      )}

      {marketBlocked && !confirming && !done && (
        <p className="text-sm text-slate-500">{MARKET_CLOSED_HINT}</p>
      )}

      {confirming && (
        <div className="flex flex-col gap-3 rounded border border-red-200 bg-red-50 p-3">
          <p className="text-sm text-red-800">
            This liquidates every open position at market and stops the
            portfolio. Are you sure?
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={handleConfirm}
              disabled={close.isPending}
              aria-busy={close.isPending}
              className="rounded bg-red-600 px-4 py-2 font-medium text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {close.isPending ? 'Closing…' : 'Confirm close'}
            </button>
            <button
              type="button"
              onClick={() => setConfirming(false)}
              disabled={close.isPending}
              className="rounded border border-slate-300 px-4 py-2 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {close.isError && (
        <p
          role="alert"
          className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {closeErrorMessage(close.error)}
        </p>
      )}

      {done && close.data && <CloseResult result={close.data} />}
    </>
  );
}

/**
 * Close-portfolio action for an AI-managed session: liquidates every open
 * position immediately and stops the session. Guarded behind an explicit confirm
 * step because it is irreversible. The button is only enabled for an active
 * session; a stopped/paused session shows a disabled note instead. Composes the
 * shared hook + button + feedback into a single self-contained card.
 */
export function SessionCloseCard({
  sessionId,
  status,
}: {
  sessionId: string;
  status: string | undefined;
}) {
  const action = useCloseAction(sessionId, status);
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            Close portfolio
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            Immediately sell all open positions and stop this portfolio. This
            can&rsquo;t be undone.
          </p>
        </div>
        <CloseButton action={action} />
      </div>
      {action.hasFeedback && (
        <div className="mt-3 flex flex-col gap-3">
          <CloseFeedback action={action} />
        </div>
      )}
    </div>
  );
}

export default SessionCloseCard;
