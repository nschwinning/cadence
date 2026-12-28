import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAIRuns } from '../../api/aiPortfolio';
import { useWatchlistUpdates } from '../../api/watchlist';
import type { AIPortfolioEvent, WatchlistUpdate } from '../../types/api';
import { AllUsersToggle, ownerLabel } from '../../components/AllUsersToggle';
import { EventStatusBadge } from './EventStatusBadge';
import { formatUpdateDuration } from './watchlistUpdateDuration';

/** How many of the newest runs the history shows. */
const HISTORY_LIMIT = 50;

/** Format an ISO timestamp for display, or an em dash when absent. */
function ts(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : '—';
}

/** Which run types the history can be filtered to. */
type TypeFilter = 'all' | 'build' | 'rebalance' | 'close' | 'watchlist';

const TYPE_FILTERS: { value: TypeFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'build', label: 'Builds' },
  { value: 'rebalance', label: 'Rebalances' },
  { value: 'close', label: 'Closes' },
  { value: 'watchlist', label: 'Watchlist' },
];

type HistoryEntry =
  | { readonly kind: 'portfolio'; readonly time: string; readonly run: AIPortfolioEvent }
  | { readonly kind: 'watchlist'; readonly time: string; readonly update: WatchlistUpdate };

/** The newest entries of both lists; each list must hold its own newest `HISTORY_LIMIT`. */
function mergeHistory(
  runs: readonly AIPortfolioEvent[],
  updates: readonly WatchlistUpdate[],
): readonly HistoryEntry[] {
  const entries: HistoryEntry[] = [
    ...runs.map((run) => ({ kind: 'portfolio', time: run.created_at, run }) as const),
    ...updates.map((update) => ({ kind: 'watchlist', time: update.started_at, update }) as const),
  ];
  return entries
    .sort((a, b) => Date.parse(b.time) - Date.parse(a.time))
    .slice(0, HISTORY_LIMIT);
}

function WatchlistUpdateRow({
  update,
  showOwner,
}: {
  readonly update: WatchlistUpdate;
  readonly showOwner: boolean;
}) {
  return (
    <tr className="border-b border-slate-100 hover:bg-slate-50">
      <td className="px-4 py-3 font-semibold">
        <Link
          to={`/runs/watchlist/${update.id}`}
          className="text-emerald-700 hover:text-emerald-800 hover:underline focus:outline-none focus:ring-1 focus:ring-emerald-500"
        >
          {ts(update.started_at)}
        </Link>
      </td>
      <td className="px-4 py-3 text-slate-700">Watchlist update</td>
      <td className="px-4 py-3">
        <EventStatusBadge status={update.status} />
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
        {update.added.length + update.removed.length}
      </td>
      <td className="px-4 py-3 text-right text-slate-400">—</td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-500">
        {formatUpdateDuration(update)}
      </td>
      <td className="px-4 py-3 text-slate-400">—</td>
      {showOwner && <td className="px-4 py-3 text-slate-400">—</td>}
    </tr>
  );
}

function RunRow({ run, showOwner = false }: { run: AIPortfolioEvent; showOwner?: boolean }) {
  return (
    <tr className="border-b border-slate-100 hover:bg-slate-50">
      <td className="px-4 py-3 font-semibold">
        <Link
          to={`/runs/${run.id}`}
          className="text-emerald-700 hover:text-emerald-800 hover:underline focus:outline-none focus:ring-1 focus:ring-emerald-500"
        >
          {ts(run.created_at)}
        </Link>
      </td>
      <td className="px-4 py-3 capitalize text-slate-700">{run.event_type}</td>
      <td className="px-4 py-3">
        <EventStatusBadge status={run.status} />
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
        {run.actions_taken?.length ?? 0}
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
        {run.research?.length ?? 0}
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-500">
        {run.duration_ms === null ? '—' : `${run.duration_ms} ms`}
      </td>
      <td className="px-4 py-3">
        {run.session_id ? (
          <Link
            to={`/paper-trading/${run.session_id}`}
            className="text-emerald-700 hover:underline"
          >
            Session
          </Link>
        ) : (
          <span className="text-slate-400">—</span>
        )}
      </td>
      {showOwner && <td className="px-4 py-3 text-slate-600">{ownerLabel(run.owner)}</td>}
    </tr>
  );
}

export function RunsPage() {
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all');
  const [allUsers, setAllUsers] = useState(false);
  const showsRuns = typeFilter !== 'watchlist';
  const showsUpdates = typeFilter === 'all' || typeFilter === 'watchlist';
  const runsQuery = useAIRuns(
    {
      eventType: typeFilter === 'all' || typeFilter === 'watchlist' ? undefined : typeFilter,
      limit: HISTORY_LIMIT,
      allUsers,
    },
    { enabled: showsRuns },
  );
  const updatesQuery = useWatchlistUpdates({ limit: HISTORY_LIMIT, enabled: showsUpdates });
  const isError = (showsRuns && runsQuery.isError) || (showsUpdates && updatesQuery.isError);
  const isPending =
    !isError &&
    ((showsRuns && runsQuery.isPending) || (showsUpdates && updatesQuery.isPending));
  // A disabled query keeps its cached data, so each list is read only if the filter shows it.
  const runs = showsRuns ? runsQuery.data : undefined;
  const updates = showsUpdates ? updatesQuery.data : undefined;
  const entries = mergeHistory(runs?.items ?? [], updates?.items ?? []);
  const total = (runs?.total ?? 0) + (updates?.total ?? 0);

  return (
    <section className="flex flex-col gap-6">
      <h1 className="text-2xl font-bold tracking-tight text-slate-900">
        Runs
      </h1>

      <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 p-4">
          <h2 className="text-lg font-semibold text-slate-900">History</h2>
          {!isPending && !isError && total > 0 && (
            <span className="text-sm text-slate-500">{total} total</span>
          )}
          <div className="ml-auto">
            <AllUsersToggle checked={allUsers} onChange={setAllUsers} />
          </div>
          <div className="inline-flex rounded-md border border-slate-200 p-0.5">
            {TYPE_FILTERS.map((f) => (
              <button
                key={f.value}
                type="button"
                onClick={() => setTypeFilter(f.value)}
                aria-pressed={typeFilter === f.value}
                className={`rounded px-2 py-1 sm:px-3 text-sm font-medium ${
                  typeFilter === f.value
                    ? 'bg-emerald-500 text-white'
                    : 'text-slate-600 hover:bg-slate-50'
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        {isPending && (
          <p role="status" aria-live="polite" className="p-6 text-slate-500">
            Loading runs…
          </p>
        )}

        {isError && (
          <div
            role="alert"
            className="m-4 rounded border border-red-300 bg-red-50 p-4 text-red-800"
          >
            <p className="font-semibold">Could not load runs</p>
            <p className="mt-1 text-sm">Please try again later.</p>
          </div>
        )}

        {!isPending && !isError && entries.length === 0 && (
          <p className="p-6 text-slate-500">
            {typeFilter === 'watchlist'
              ? 'The watchlist has not been updated yet.'
              : 'No runs yet. Build or rebalance a portfolio to record one.'}
          </p>
        )}

        {!isPending && !isError && entries.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                  <th className="px-4 py-3">Run</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                  <th className="px-4 py-3 text-right">Searches</th>
                  <th className="px-4 py-3 text-right">Duration</th>
                  <th className="px-4 py-3">Session</th>
                  {allUsers && <th className="px-4 py-3">Owner</th>}
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) =>
                  entry.kind === 'portfolio' ? (
                    <RunRow key={entry.run.id} run={entry.run} showOwner={allUsers} />
                  ) : (
                    <WatchlistUpdateRow
                      key={`watchlist-${entry.update.id}`}
                      update={entry.update}
                      showOwner={allUsers}
                    />
                  ),
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

export default RunsPage;
