import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  DEFAULT_SESSIONS_PARAMS,
  useSessions,
} from '../../api/paperTrading';
import { DEFAULT_PORTFOLIOS_PARAMS, usePortfolios } from '../../api/portfolios';
import type { PaperTradingSession, Portfolio } from '../../types/api';
import { formatAge, formatCurrency } from '../../lib/format';
import { managerLabel } from '../../lib/portfolioManager';
import { SessionComparisonChart } from './SessionComparisonChart';
import { NewPortfolioForm } from '../portfolios/NewPortfolioForm';
import { Modal } from '../../components/Modal';
import { RequireRole } from '../../auth/RequireRole';
import { AllUsersToggle, ownerLabel } from '../../components/AllUsersToggle';
import { QueryErrorState } from '../../components/QueryErrorState';

/**
 * Compact schedule indicator. Keeps the column narrow by rendering a single
 * glyph with the full schedule exposed via `title`/`aria-label`.
 */
const SCHEDULE_META: Record<string, { short: string; label: string }> = {
  DAILY_REBALANCING: { short: 'D', label: 'Daily rebalancing' },
  WEEKLY_REBALANCING: { short: 'W', label: 'Weekly rebalancing' },
  MONTHLY_REBALANCING: { short: 'M', label: 'Monthly rebalancing' },
  SCHEDULED: { short: 'S', label: 'Scheduled' },
};

function ScheduleBadge({ mode }: { mode: string }) {
  const meta = SCHEDULE_META[mode] ?? {
    short: mode.charAt(0) || '—',
    label: mode,
  };
  return (
    <span
      title={meta.label}
      aria-label={meta.label}
      className="inline-flex h-6 min-w-[1.5rem] items-center justify-center rounded-md bg-slate-100 px-1.5 text-xs font-semibold text-slate-600"
    >
      {meta.short}
    </span>
  );
}

/** Status pill colors per session status. */
const STATUS_STYLES: Record<string, string> = {
  active: 'bg-emerald-100 text-emerald-800',
  paused: 'bg-amber-100 text-amber-800',
  stopped: 'bg-slate-100 text-slate-700',
};

/** Muted gain/loss colour for a signed numeric cell. */
function signClass(value: number): string {
  if (value > 0) return 'text-emerald-700';
  if (value < 0) return 'text-red-700';
  return 'text-slate-700';
}

function StatusBadge({ status }: { status: string }) {
  const className = STATUS_STYLES[status] ?? 'bg-slate-100 text-slate-700';
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ${className}`}
    >
      {status}
    </span>
  );
}

function SessionRow({
  session,
  portfolio,
  showOwner = false,
}: {
  session: PaperTradingSession;
  /** The session's portfolio definition, resolved by `portfolio_id` (may be absent). */
  portfolio: Portfolio | undefined;
  /** Show the owner column (admins viewing all users). */
  showOwner?: boolean;
}) {
  const isArchived = session.archived_at !== null;
  return (
    <tr className="border-b border-slate-100 hover:bg-slate-50">
      <td className="px-4 py-3 font-semibold">
        <Link
          to={`/portfolios/${session.id}`}
          className="text-emerald-700 hover:text-emerald-800 hover:underline focus:outline-none focus:ring-1 focus:ring-emerald-500"
        >
          {session.portfolio_name || managerLabel(session.strategy_key)}
        </Link>
        {isArchived && (
          <span className="ml-2 inline-flex items-center rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-500">
            Archived
          </span>
        )}
        <span className="mt-0.5 block text-xs font-normal text-slate-500">
          {managerLabel(session.strategy_key)}
        </span>
      </td>
      <td className="px-4 py-3">
        <StatusBadge status={session.status} />
      </td>
      <td
        className="px-4 py-3 text-slate-700"
        title={new Date(session.created_at).toLocaleString()}
      >
        {formatAge(session.created_at)}
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
        {portfolio ? portfolio.stocks.length : '—'}
      </td>
      <td className="px-4 py-3 text-slate-700">
        <ScheduleBadge mode={session.schedule_mode} />
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
        {formatCurrency(session.allocated_capital)}
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
        {session.total_trades}
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
        {formatCurrency(session.current_value)}
      </td>
      <td
        className={`px-4 py-3 text-right tabular-nums font-medium ${signClass(session.realised_pnl)}`}
      >
        {formatCurrency(session.realised_pnl)}
      </td>
      <td
        className={`px-4 py-3 text-right tabular-nums font-medium ${signClass(session.unrealised_pnl)}`}
      >
        {formatCurrency(session.unrealised_pnl)}
      </td>
      <td className="px-4 py-3 text-slate-500">
        {session.last_run_at
          ? new Date(session.last_run_at).toLocaleString()
          : '—'}
      </td>
      {showOwner && <td className="px-4 py-3 text-slate-600">{ownerLabel(session.owner)}</td>}
    </tr>
  );
}

export function PaperTradingPage() {
  const [showArchived, setShowArchived] = useState(false);
  const [allUsers, setAllUsers] = useState(false);
  const [buildOpen, setBuildOpen] = useState(false);
  const { data, isPending, isError, error, refetch, isFetching } = useSessions({
    ...DEFAULT_SESSIONS_PARAMS,
    includeArchived: showArchived,
    allUsers,
  });
  // Resolve each session's portfolio definition (risk profile, holdings count).
  // Include archived portfolios so an archived session's definition still
  // resolves; a session whose portfolio cannot be resolved renders em dashes.
  const { data: portfoliosData } = usePortfolios({
    ...DEFAULT_PORTFOLIOS_PARAMS,
    includeArchived: true,
  });
  const portfoliosById = useMemo(() => {
    const map = new Map<string, Portfolio>();
    for (const p of portfoliosData?.items ?? []) map.set(p.id, p);
    return map;
  }, [portfoliosData]);
  // One stable order everywhere: oldest-created first. Independent of when a session
  // was last updated/rebalanced, so a new session appends at the end rather than
  // reshuffling the list. ISO `created_at` strings compare lexicographically; id
  // breaks any tie deterministically.
  const sessions = [...(data?.items ?? [])].sort(
    (a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id),
  );
  const total = data?.total ?? 0;

  return (
    <section className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Portfolios
        </h1>
        <RequireRole role="trader">
          <button
            type="button"
            onClick={() => setBuildOpen(true)}
            className="rounded bg-emerald-500 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-1"
          >
            New portfolio
          </button>
        </RequireRole>
      </div>

      <Modal
        open={buildOpen}
        onClose={() => setBuildOpen(false)}
        title="New portfolio"
      >
        <NewPortfolioForm />
      </Modal>

      <SessionComparisonChart />

      <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center gap-3 border-b border-slate-200 p-4">
          <h2 className="text-lg font-semibold text-slate-900">Portfolios</h2>
          {!isPending && !isError && total > 0 && (
            <span className="text-sm text-slate-500">{total} total</span>
          )}
          <div className="ml-auto flex items-center gap-4">
          <AllUsersToggle checked={allUsers} onChange={setAllUsers} />
          <label className="flex items-center gap-2 text-sm text-slate-600">
            <input
              type="checkbox"
              checked={showArchived}
              onChange={(event) => setShowArchived(event.target.checked)}
              className="h-4 w-4 rounded border-slate-300"
            />
            Show archived
          </label>
          </div>
        </div>

        {isPending && (
          <p role="status" aria-live="polite" className="p-6 text-slate-500">
            Loading sessions…
          </p>
        )}

        {isError && (
          <QueryErrorState
            title="Could not load sessions"
            error={error}
            onRetry={() => void refetch()}
            retrying={isFetching}
            className="m-4"
          />
        )}

        {!isPending && !isError && sessions.length === 0 && (
          <p className="p-6 text-slate-500">
            No portfolios yet. Use “New portfolio” to get started.
          </p>
        )}

        {!isPending && !isError && sessions.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1000px] border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                  <th className="px-4 py-3">Portfolio</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Age</th>
                  <th className="px-4 py-3 text-right">Holdings</th>
                  <th className="px-4 py-3">Schedule</th>
                  <th className="px-4 py-3 text-right">Capital</th>
                  <th className="px-4 py-3 text-right">Trades</th>
                  <th className="px-4 py-3 text-right">Value</th>
                  <th className="px-4 py-3 text-right">Realised P&amp;L</th>
                  <th className="px-4 py-3 text-right">Unrealised P&amp;L</th>
                  <th className="px-4 py-3">Last Run</th>
                  {allUsers && <th className="px-4 py-3">Owner</th>}
                </tr>
              </thead>
              <tbody>
                {sessions.map((session) => (
                  <SessionRow
                    key={session.id}
                    session={session}
                    portfolio={portfoliosById.get(session.portfolio_id)}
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

export default PaperTradingPage;
