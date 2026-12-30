import { useState } from 'react';
import { describeRequestError } from '../../api/errors';
import { useSetWatchlistTarget, useWatchlistState } from '../../api/watchlist';
import { RequireRole } from '../../auth/RequireRole';
import { BUTTON_CLASS, Card } from '../../components/Card';
import { LastUpdateSummary } from '../../components/LastUpdateSummary';
import { QueryErrorState } from '../../components/QueryErrorState';
import { WATCHLIST_INDEX_NAME } from '../../lib/universes';
import type { WatchlistState, WatchlistUpdate } from '../../types/api';

/** Allowed target in percent of the S&P 500 universe; the backend enforces the same range. */
const MIN_PERCENT = 1;
const MAX_PERCENT = 50;

function stockCount(count: number): string {
  return `${count} ${count === 1 ? 'stock' : 'stocks'}`;
}

/** The entered percentage, or `null` unless it is a whole number in the allowed range. */
function parsePercent(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  const percent = Number(text);
  return percent >= MIN_PERCENT && percent <= MAX_PERCENT ? percent : null;
}

/** Mirrors the backend's `target_size`: rounded half up and at least one stock. */
function targetSize(percent: number, universeSize: number): number {
  return Math.max(1, Math.round((percent * universeSize) / 100));
}

function LastUpdate({ update }: { readonly update: WatchlistUpdate | null }) {
  if (update === null) {
    return <p className="text-sm text-slate-500">The watchlist has not been updated yet.</p>;
  }
  const added = update.added.length;
  const removed = update.removed.length;
  return (
    <LastUpdateSummary
      update={update}
      changes={
        added + removed === 0
          ? 'No stock was added or removed.'
          : `${added} added, ${removed} removed.`
      }
      detailPath={`/runs/watchlist/${update.id}`}
    />
  );
}

function TargetForm({ state }: { readonly state: WatchlistState }) {
  const save = useSetWatchlistTarget();
  const [entered, setEntered] = useState<string | null>(null);

  const text = entered ?? String(state.target_percent ?? '');
  const percent = parsePercent(text);

  const submit = (next: number | null) => {
    save.mutate(next, { onSuccess: () => setEntered(null) });
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (percent !== null) submit(percent);
      }}
      className="flex flex-col gap-2"
    >
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="watchlist-target" className="text-sm text-slate-600">
          Target size in % of the {WATCHLIST_INDEX_NAME} universe
        </label>
        <input
          id="watchlist-target"
          type="number"
          min={MIN_PERCENT}
          max={MAX_PERCENT}
          step={1}
          value={text}
          disabled={save.isPending}
          onChange={(event) => {
            setEntered(event.target.value);
            save.reset();
          }}
          className="w-20 rounded border border-slate-300 px-2 py-1.5 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500 disabled:opacity-60"
        />
        <button
          type="submit"
          className={BUTTON_CLASS}
          disabled={save.isPending || percent === null || percent === state.target_percent}
        >
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        {state.target_percent !== null && (
          <button
            type="button"
            className={BUTTON_CLASS}
            disabled={save.isPending}
            onClick={() => submit(null)}
          >
            Turn off
          </button>
        )}
      </div>
      <p aria-live="polite" className="text-sm text-slate-600">
        {percent === null
          ? `Enter a whole number from ${MIN_PERCENT} to ${MAX_PERCENT}.`
          : `${percent}% of the ${stockCount(state.universe_size)} in the ${WATCHLIST_INDEX_NAME} universe means ${stockCount(targetSize(percent, state.universe_size))}.`}
      </p>
      <p className="text-sm text-amber-800">
        Each week, stocks are removed and new ones added to reach this size. Portfolios sell
        removed stocks right away, whatever their rebalance schedule.
      </p>
      {save.isError && (
        <p role="alert" className="text-sm text-red-700">
          Could not save the target. {describeRequestError(save.error).message}
        </p>
      )}
    </form>
  );
}

/** The automatic weekly update of the watchlist: its target, its last result, and the setting. */
export function WeeklyUpdateCard() {
  const { data: state, isPending, isError, error, refetch, isFetching } = useWatchlistState();
  return (
    <Card title="Weekly update">
      <div className="flex flex-col gap-4 p-4">
        {isPending && (
          <p role="status" className="text-sm text-slate-500">
            Loading the weekly update…
          </p>
        )}
        {isError && (
          <QueryErrorState
            title="Weekly update unavailable"
            error={error}
            onRetry={() => void refetch()}
            retrying={isFetching}
          />
        )}
        {state && (
          <>
            <p className="text-sm text-slate-700">
              {state.target_percent === null || state.target_size === null
                ? 'The weekly update is off.'
                : `Target: ${stockCount(state.target_size)}, ${state.target_percent}% of the ${WATCHLIST_INDEX_NAME} universe.`}{' '}
              Current size: {stockCount(state.current_size)}.
            </p>
            {state.target_percent !== null && (
              <p className="text-sm text-slate-500">
                The watchlist is also updated after each monthly update of the{' '}
                {WATCHLIST_INDEX_NAME} universe, because stocks can move from here into it.
              </p>
            )}
            <RequireRole role="admin">
              <TargetForm state={state} />
            </RequireRole>
            <LastUpdate update={state.last_update} />
          </>
        )}
      </div>
    </Card>
  );
}
