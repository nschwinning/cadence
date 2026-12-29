import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ChangedStockText } from '../../components/ChangedStockText';
import type { AutomaticUpdate, ChangedStock } from '../../types/api';
import { EventStatusBadge } from './EventStatusBadge';
import { RunCard } from './RunCard';
import { formatUpdateDuration } from './updateDuration';

function Fact({ label, children }: { readonly label: string; readonly children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

function ChangedStocksCard({ title, stocks }: StockGroup) {
  if (stocks.length === 0) return null;
  return (
    <RunCard title={title} count={stocks.length}>
      <ul className="divide-y divide-slate-100">
        {stocks.map((stock) => (
          <li key={stock.ticker} className="p-4 text-sm">
            <ChangedStockText stock={stock} />
          </li>
        ))}
      </ul>
    </RunCard>
  );
}

interface StockGroup {
  readonly title: string;
  readonly stocks: readonly ChangedStock[];
}

/** One automatic update: its facts, how it ended, and the changed stocks in groups. */
export function UpdateDetail({
  title,
  update,
  targetStocks,
  groups,
  unchangedText,
}: {
  readonly title: string;
  readonly update: AutomaticUpdate;
  readonly targetStocks: number;
  readonly groups: readonly StockGroup[];
  readonly unchangedText: string;
}) {
  const isUnchanged = groups.every((group) => group.stocks.length === 0);
  return (
    <>
      <header className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">{title}</h1>
          <EventStatusBadge status={update.status} />
        </div>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Fact label="Started">{new Date(update.started_at).toLocaleString()}</Fact>
          <Fact label="Duration">{formatUpdateDuration(update)}</Fact>
          <Fact label="Target size">
            {targetStocks} {targetStocks === 1 ? 'stock' : 'stocks'}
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
        <p className="text-slate-500">{unchangedText}</p>
      )}
      {groups.map((group) => (
        <ChangedStocksCard key={group.title} {...group} />
      ))}
    </>
  );
}

/** The frame of an update's page; `name` completes "Loading …" and "Could not load the …". */
export function UpdatePageFrame({
  name,
  isPending,
  isError,
  children,
}: {
  readonly name: string;
  readonly isPending: boolean;
  readonly isError: boolean;
  readonly children: ReactNode;
}) {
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
          Loading {name}…
        </p>
      )}
      {isError ? (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-4 text-red-800">
          <p className="font-semibold">Could not load the {name}</p>
          <p className="mt-1 text-sm">
            It may not exist. Return to the{' '}
            <Link to="/runs" className="underline">
              runs list
            </Link>
            .
          </p>
        </div>
      ) : (
        children
      )}
    </section>
  );
}
