import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useWatchlistUpdate } from '../../api/watchlist';
import type { ChangedWatchlistStock, WatchlistUpdate } from '../../types/api';
import { EventStatusBadge } from './EventStatusBadge';
import { RunCard } from './RunCard';
import { formatUpdateDuration } from './watchlistUpdateDuration';

function Fact({ label, children }: { readonly label: string; readonly children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

function ChangedStocksCard({
  title,
  stocks,
}: {
  readonly title: string;
  readonly stocks: readonly ChangedWatchlistStock[];
}) {
  if (stocks.length === 0) return null;
  return (
    <RunCard title={title} count={stocks.length}>
      <ul className="divide-y divide-slate-100">
        {stocks.map((stock) => (
          <li key={stock.ticker} className="p-4 text-sm">
            <p>
              <span className="font-semibold text-slate-900">{stock.ticker}</span>{' '}
              <span className="text-slate-500">{stock.name}</span>
            </p>
            <p className="mt-1 break-words text-slate-700">{stock.reason}</p>
          </li>
        ))}
      </ul>
    </RunCard>
  );
}

function UpdateDetail({ update }: { readonly update: WatchlistUpdate }) {
  const isUnchanged = update.added.length === 0 && update.removed.length === 0;
  return (
    <>
      <header className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Watchlist update</h1>
          <EventStatusBadge status={update.status} />
        </div>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Fact label="Started">{new Date(update.started_at).toLocaleString()}</Fact>
          <Fact label="Duration">{formatUpdateDuration(update)}</Fact>
          <Fact label="Target size">
            {update.target_size} {update.target_size === 1 ? 'stock' : 'stocks'}
          </Fact>
        </dl>
      </header>
      {update.status === 'running' && <p className="text-slate-500">The update is running.</p>}
      {update.status === 'failed' && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-4 text-red-800">
          <p className="font-semibold">The update failed.</p>
          <p className="mt-1 whitespace-pre-wrap break-words text-sm">{update.error}</p>
        </div>
      )}
      {update.status === 'succeeded' && isUnchanged && (
        <p className="text-slate-500">No stock was added or removed.</p>
      )}
      <ChangedStocksCard title="Added" stocks={update.added} />
      <ChangedStocksCard title="Removed" stocks={update.removed} />
    </>
  );
}

/** One weekly update of the watchlist: which stocks it added and removed, and why. */
export function WatchlistUpdatePage() {
  const { updateId = '' } = useParams<{ updateId: string }>();
  const { data: update, isPending, isError } = useWatchlistUpdate(updateId);

  return (
    <section className="flex flex-col gap-6">
      <Link
        to="/runs"
        className="inline-flex items-center gap-1 text-sm font-medium text-emerald-700 hover:text-emerald-800 hover:underline"
      >
        <span aria-hidden="true">←</span> Back to runs
      </Link>
      {isPending && (
        <p role="status" aria-live="polite" className="text-slate-500">
          Loading watchlist update…
        </p>
      )}
      {isError && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-4 text-red-800">
          <p className="font-semibold">Could not load the watchlist update</p>
          <p className="mt-1 text-sm">
            It may not exist. Return to the{' '}
            <Link to="/runs" className="underline">
              runs list
            </Link>
            .
          </p>
        </div>
      )}
      {!isError && update && <UpdateDetail update={update} />}
    </section>
  );
}
