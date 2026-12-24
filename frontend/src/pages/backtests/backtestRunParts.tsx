// Page parts shared by bot runs and portfolio runs.
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  isLiveBacktest,
  useCancelBacktest,
  useDownloadBacktestReport,
} from '../../api/backtests';
import { describeRequestError } from '../../api/errors';
import { useIsOwn } from '../../api/me';
import { useHasRole } from '../../auth/useRoles';
import { ownerLabel } from '../../components/AllUsersToggle';
import { BUTTON_CLASS } from '../../components/Card';
import { formatTooltipDate } from '../../lib/format';
import type { BacktestCoverage, BacktestListItem } from '../../types/api';
import {
  BAR_SIZE_LABELS,
  BacktestProgress,
  BacktestStatusBadge,
  PRIMARY_BUTTON_CLASS,
} from './backtestUi';

export function BackToBacktests() {
  return (
    <Link to="/backtests" className="text-sm text-emerald-700 hover:underline">
      ← Backtests
    </Link>
  );
}

export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

/** Title, state and actions of a run; the settings follow as children. */
export function RunHeader({
  title,
  run,
  children,
}: {
  title: string;
  run: BacktestListItem;
  children: ReactNode;
}) {
  const isOwn = useIsOwn(run.owner_user_id);
  const canTrade = useHasRole('trader');
  const cancel = useCancelBacktest();
  const download = useDownloadBacktestReport();
  const failed = [cancel, download].find((mutation) => mutation.isError);

  return (
    <header className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            {title} of {new Date(run.created_at).toLocaleString()}
          </h1>
          <BacktestStatusBadge status={run.status} />
          {!isOwn && (
            <span className="text-sm text-slate-500">Owner: {ownerLabel(run.owner)}</span>
          )}
        </div>
        {isLiveBacktest(run.status) && isOwn && canTrade && (
          <button
            type="button"
            onClick={() => cancel.mutate(run.id)}
            disabled={cancel.isPending}
            className={BUTTON_CLASS}
          >
            {cancel.isPending ? 'Cancelling…' : 'Cancel'}
          </button>
        )}
        {run.status === 'succeeded' && (
          <button
            type="button"
            onClick={() => download.mutate(run)}
            disabled={download.isPending}
            className={PRIMARY_BUTTON_CLASS}
          >
            {download.isPending ? 'Preparing report…' : 'Download report'}
          </button>
        )}
      </div>
      {isLiveBacktest(run.status) && (
        <div className="mt-4">
          <BacktestProgress run={run} />
        </div>
      )}
      {run.error !== null && <p className="mt-3 text-sm text-red-700">{run.error}</p>}
      {failed && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          {describeRequestError(failed.error).message}
        </p>
      )}
      {children}
    </header>
  );
}

/** Stocks whose stored prices do not cover the whole period, per bar size. */
function CoverageGaps({ coverage }: { coverage: readonly BacktestCoverage[] }) {
  const missing = coverage.filter((entry) => entry.first_day === null);
  const late = coverage.filter((entry) => entry.first_day !== null && entry.starts_late);
  if (missing.length === 0 && late.length === 0) return null;
  return (
    <details className="mt-3">
      <summary className="cursor-pointer font-medium">
        Some prices are incomplete ({missing.length + late.length} series)
      </summary>
      <ul className="mt-2 list-disc pl-5">
        {missing.map((entry) => (
          <li key={`${entry.ticker}-${entry.bar_size}`}>
            {entry.ticker}, {BAR_SIZE_LABELS[entry.bar_size]}: no prices
          </li>
        ))}
        {late.map((entry) => (
          <li key={`${entry.ticker}-${entry.bar_size}`}>
            {entry.ticker}, {BAR_SIZE_LABELS[entry.bar_size]}: prices only from{' '}
            {entry.first_day !== null && formatTooltipDate(entry.first_day)}
          </li>
        ))}
      </ul>
    </details>
  );
}

export function ResultLimits({
  limits,
  coverage,
}: {
  limits: readonly string[];
  coverage: readonly BacktestCoverage[];
}) {
  return (
    <aside
      aria-label="Limits of these results"
      className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
    >
      <h2 className="font-semibold">Limits of these results</h2>
      <ul className="mt-2 list-disc pl-5">
        {limits.map((limit) => (
          <li key={limit}>{limit}</li>
        ))}
      </ul>
      <CoverageGaps coverage={coverage} />
    </aside>
  );
}
