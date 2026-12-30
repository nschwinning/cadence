import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAIRuns } from '../../api/aiPortfolio';
import { useUniverseUpdates } from '../../api/universe';
import { useWatchlistUpdates } from '../../api/watchlist';
import { UNIVERSE_NAMES } from '../../lib/universes';
import type { AIPortfolioEvent, AutomaticUpdate, UniverseUpdate, WatchlistUpdate } from '../../types/api';
import { AllUsersToggle, ownerLabel } from '../../components/AllUsersToggle';
import { EventStatusBadge } from './EventStatusBadge';
import { formatUpdateDuration } from './updateDuration';

/** How many of the newest runs the history shows. */
const HISTORY_LIMIT = 50;

/** Format an ISO timestamp for display, or an em dash when absent. */
function ts(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : '—';
}

/** Which run types the history can be filtered to. */
type TypeFilter = 'all' | 'build' | 'rebalance' | 'close' | 'watchlist' | 'universe';

const TYPE_FILTERS: { value: TypeFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'build', label: 'Builds' },
  { value: 'rebalance', label: 'Rebalances' },
  { value: 'close', label: 'Closes' },
  { value: 'watchlist', label: 'Watchlist' },
  { value: 'universe', label: 'Universe' },
];

type HistoryEntry =
  | { readonly kind: 'portfolio'; readonly time: string; readonly run: AIPortfolioEvent }
  | { readonly kind: 'watchlist'; readonly time: string; readonly update: WatchlistUpdate }
  | { readonly kind: 'universe'; readonly time: string; readonly update: UniverseUpdate };

/** The newest entries of all lists; each list must hold its own newest `HISTORY_LIMIT`. */
function mergeHistory({
  runs,
  watchlistUpdates,
  universeUpdates,
}: {
  readonly runs: readonly AIPortfolioEvent[];
  readonly watchlistUpdates: readonly WatchlistUpdate[];
  readonly universeUpdates: readonly UniverseUpdate[];
}): readonly HistoryEntry[] {
  const entries: HistoryEntry[] = [
    ...runs.map((run) => ({ kind: 'portfolio', time: run.created_at, run }) as const),
    ...watchlistUpdates.map(
      (update) => ({ kind: 'watchlist', time: update.started_at, update }) as const,
    ),
    ...universeUpdates.map(
      (update) => ({ kind: 'universe', time: update.started_at, update }) as const,
    ),
  ];
  return entries
    .sort((a, b) => Date.parse(b.time) - Date.parse(a.time))
    .slice(0, HISTORY_LIMIT);
}

function UpdateRow({
  type,
  update,
  changes,
  detailPath,
  showOwner,
}: {
  readonly type: string;
  readonly update: AutomaticUpdate;
  readonly changes: string;
  readonly detailPath: string;
  readonly showOwner: boolean;
}) {
  return (
    <tr className="border-b border-slate-100 hover:bg-slate-50">
      <td className="px-4 py-3 font-semibold">
        <Link
          to={detailPath}
          className="text-emerald-700 hover:text-emerald-800 hover:underline focus:outline-none focus:ring-1 focus:ring-emerald-500"
        >
          {ts(update.started_at)}
        </Link>
      </td>
      <td className="px-4 py-3 text-slate-700">{type}</td>
      <td className="px-4 py-3">
        <EventStatusBadge status={update.status} />
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">{changes}</td>
      <td className="px-4 py-3 text-right text-slate-400">—</td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-500">
        {formatUpdateDuration(update)}
      </td>
      <td className="px-4 py-3 text-slate-400">—</td>
      {showOwner && <td className="px-4 py-3 text-slate-400">—</td>}
    </tr>
  );
}

function HistoryRow({
  entry,
  showOwner,
}: {
  readonly entry: HistoryEntry;
  readonly showOwner: boolean;
}) {
  switch (entry.kind) {
    case 'portfolio':
      return <RunRow run={entry.run} showOwner={showOwner} />;
    case 'watchlist':
      return (
        <UpdateRow
          type="Watchlist update"
          update={entry.update}
          changes={String(entry.update.added.length + entry.update.removed.length)}
          detailPath={`/runs/watchlist/${entry.update.id}`}
          showOwner={showOwner}
        />
      );
    case 'universe':
      return (
        <UpdateRow
          type={`Universe update: ${UNIVERSE_NAMES[entry.update.universe]}`}
          update={entry.update}
          changes={`${entry.update.added.length} added, ${entry.update.removed.length} removed, ${entry.update.moved.length} moved`}
          detailPath={`/runs/universe/${entry.update.id}`}
          showOwner={showOwner}
        />
      );
  }
}

/** Shown when the filter finds nothing. */
function emptyText(filter: TypeFilter): string {
  switch (filter) {
    case 'watchlist':
      return 'The watchlist has not been updated yet.';
    case 'universe':
      return 'No universe has been updated yet.';
    case 'all':
    case 'build':
    case 'rebalance':
    case 'close':
      return 'No runs yet. Build or rebalance a portfolio to record one.';
  }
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
  const isUpdateFilter = typeFilter === 'watchlist' || typeFilter === 'universe';
  const runsQuery = useAIRuns(
    {
      eventType: typeFilter === 'all' || isUpdateFilter ? undefined : typeFilter,
      limit: HISTORY_LIMIT,
      allUsers,
    },
    { enabled: !isUpdateFilter },
  );
  const showsWatchlist = typeFilter === 'all' || typeFilter === 'watchlist';
  const watchlistQuery = useWatchlistUpdates({ limit: HISTORY_LIMIT, enabled: showsWatchlist });
  const showsUniverse = typeFilter === 'all' || typeFilter === 'universe';
  const universeQuery = useUniverseUpdates({ limit: HISTORY_LIMIT, enabled: showsUniverse });
  // A disabled query keeps its cached data, so each list is read only if the filter shows it.
  const runs = isUpdateFilter ? null : runsQuery;
  const watchlistUpdates = showsWatchlist ? watchlistQuery : null;
  const universeUpdates = showsUniverse ? universeQuery : null;
  const shown = [runs, watchlistUpdates, universeUpdates].filter((query) => query !== null);
  const isError = shown.some((query) => query.isError);
  const isPending = !isError && shown.some((query) => query.isPending);
  const total = shown.reduce((sum, query) => sum + (query.data?.total ?? 0), 0);
  const entries = mergeHistory({
    runs: runs?.data?.items ?? [],
    watchlistUpdates: watchlistUpdates?.data?.items ?? [],
    universeUpdates: universeUpdates?.data?.items ?? [],
  });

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
          <div className="flex flex-wrap rounded-md border border-slate-200 p-0.5">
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
            {emptyText(typeFilter)}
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
                {entries.map((entry) => (
                  <HistoryRow
                    key={`${entry.kind}-${entry.kind === 'portfolio' ? entry.run.id : entry.update.id}`}
                    entry={entry}
                    showOwner={allUsers}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

export default RunsPage;
