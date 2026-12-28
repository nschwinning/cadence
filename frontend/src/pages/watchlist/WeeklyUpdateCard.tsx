import { useState } from 'react';
import { describeRequestError } from '../../api/errors';
import { useSetWatchlistTarget, useWatchlistState } from '../../api/watchlist';
import { RequireRole } from '../../auth/RequireRole';
import { BUTTON_CLASS, Card } from '../../components/Card';
import { QueryErrorState } from '../../components/QueryErrorState';
import type { ChangedWatchlistStock, WatchlistState, WatchlistUpdate } from '../../types/api';

/** Allowed target in percent of the universe; the backend enforces the same range. */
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

function ChangedStocks({
  title,
  stocks,
}: {
  readonly title: string;
  readonly stocks: readonly ChangedWatchlistStock[];
}) {
  if (stocks.length === 0) return null;
  return (
    <div>
      <h4 className="text-sm font-medium text-slate-700">{title}</h4>
      <ul className="mt-1 flex flex-col gap-1 text-sm text-slate-600">
        {stocks.map((stock) => (
          <li key={stock.ticker}>
            <span className="font-semibold text-slate-900">{stock.ticker}</span> ({stock.name}):{' '}
            {stock.reason}
          </li>
        ))}
      </ul>
    </div>
  );
}

function LastUpdate({ update }: { readonly update: WatchlistUpdate | null }) {
  if (update === null) {
    return <p className="text-sm text-slate-500">The watchlist has not been updated yet.</p>;
  }
  const isUnchanged = update.added.length === 0 && update.removed.length === 0;
  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold text-slate-900">
        Last update: {new Date(update.started_at).toLocaleString()}
      </h3>
      {update.status === 'running' && (
        <p className="text-sm text-slate-500">The update is running.</p>
      )}
      {update.status === 'failed' && (
        <div
          role="alert"
          className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          <p className="font-semibold">The update failed.</p>
          <p className="mt-1 whitespace-pre-wrap break-words">{update.error}</p>
        </div>
      )}
      {update.status === 'succeeded' && isUnchanged && (
        <p className="text-sm text-slate-500">No stock was added or removed.</p>
      )}
      <ChangedStocks title="Added" stocks={update.added} />
      <ChangedStocks title="Removed" stocks={update.removed} />
    </div>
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
          Target size in % of the universe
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
          : `${percent}% of ${state.universe_size} universe assets means ${stockCount(targetSize(percent, state.universe_size))}.`}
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
                : `Target: ${state.target_percent}% of the universe, ${stockCount(state.target_size)}.`}{' '}
              Current size: {stockCount(state.current_size)}.
            </p>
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
