import { useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  isLiveBacktest,
  useBacktest,
  useCancelBacktest,
  useDownloadBacktestReport,
} from '../../api/backtests';
import { describeRequestError } from '../../api/errors';
import { useIsOwn } from '../../api/me';
import { useHasRole } from '../../auth/useRoles';
import { ownerLabel } from '../../components/AllUsersToggle';
import { BUTTON_CLASS, Card } from '../../components/Card';
import { QueryErrorState } from '../../components/QueryErrorState';
import { formatCurrency, formatPercent, formatTooltipDate } from '../../lib/format';
import type {
  BacktestBarSize,
  BacktestCombination,
  BacktestComparison,
  BacktestFigures,
  BacktestRun,
  BacktestSegment,
} from '../../types/api';
import {
  BAR_SIZE_LABELS,
  BacktestProgress,
  BacktestStatusBadge,
  PRIMARY_BUTTON_CLASS,
  SEGMENT_LABELS,
  SignedReturn,
} from './backtestUi';

/** Narrower than the shared table header, so both periods fit side by side. */
const HEADER_CELL_CLASS =
  'px-2 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-500';
const NUMBER_CELL_CLASS = 'px-2 py-3 text-right tabular-nums text-slate-700';

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

function Header({ run }: { run: BacktestRun }) {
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
            Backtest of {new Date(run.created_at).toLocaleString()}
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
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        {run.segments.map((period) => (
          <Fact key={period.segment} label={SEGMENT_LABELS[period.segment]}>
            {formatTooltipDate(period.first_day)} – {formatTooltipDate(period.last_day)}
          </Fact>
        ))}
        <Fact label="Capital">{formatCurrency(run.settings.initial_capital)}</Fact>
        <Fact label="Costs per order">
          {run.settings.costs.fee_bps} bps fee, {run.settings.costs.slippage_bps} bps slippage
        </Fact>
        <Fact label="Price source">{run.settings.feed.toUpperCase()}</Fact>
        <Fact label="Bar sizes">
          {run.bar_sizes.map((size) => BAR_SIZE_LABELS[size]).join(', ')}
        </Fact>
      </dl>
      <details className="mt-4 text-sm text-slate-700">
        <summary className="cursor-pointer font-medium">
          {run.preset_names.length} presets, {run.stock_count} stocks
        </summary>
        <p className="mt-2">{run.preset_names.join(', ')}</p>
        <p className="mt-2">{run.settings.stocks.map((stock) => stock.ticker).join(', ')}</p>
      </details>
    </header>
  );
}

/** Stocks whose stored prices do not cover the whole period, per bar size. */
function CoverageGaps({ run }: { run: BacktestRun }) {
  const missing = run.coverage.filter((entry) => entry.first_day === null);
  const late = run.coverage.filter((entry) => entry.first_day !== null && entry.starts_late);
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

function SegmentCells({
  figures,
  comparison,
}: {
  figures: BacktestFigures | null;
  comparison: BacktestComparison | undefined;
}) {
  return (
    <>
      <td className={`${NUMBER_CELL_CLASS} border-l border-slate-200 font-medium`}>
        <SignedReturn value={figures?.total_return} />
      </td>
      <td className={NUMBER_CELL_CLASS}>
        <SignedReturn value={comparison?.equal_weight?.total_return} />
      </td>
      <td className={NUMBER_CELL_CLASS}>
        <SignedReturn value={comparison?.market?.total_return} />
      </td>
      <td className={NUMBER_CELL_CLASS}>
        {figures === null ? '—' : formatPercent(figures.max_drawdown)}
      </td>
      <td className={NUMBER_CELL_CLASS}>{figures === null ? '—' : figures.closed_trades}</td>
    </>
  );
}

const SEGMENT_COLUMNS = ['Return', 'Hold stocks', 'Hold SPY', 'Max drawdown', 'Trades'] as const;
const SEGMENTS: readonly BacktestSegment[] = ['selection', 'test'];

function CombinationName({
  runId,
  combination,
}: {
  runId: string;
  combination: BacktestCombination;
}) {
  const result = combination.selection ?? combination.test;
  if (result === null) return <span className="text-slate-700">{combination.preset_name}</span>;
  return (
    <Link
      to={`/backtests/${runId}/results/${result.id}`}
      className="text-emerald-700 hover:text-emerald-800 hover:underline"
    >
      {combination.preset_name}
    </Link>
  );
}

function CombinationsCard({ run }: { run: BacktestRun }) {
  const [barSize, setBarSize] = useState<BacktestBarSize | null>(null);
  const comparison = (size: BacktestBarSize, segment: BacktestSegment) =>
    run.comparisons.find((entry) => entry.bar_size === size && entry.segment === segment);
  const ranked = run.combinations
    .map((combination, index) => ({ combination, rank: index + 1 }))
    .filter(({ combination }) => barSize === null || combination.bar_size === barSize);

  return (
    <Card
      title="Combinations"
      actions={
        <label className="flex items-center gap-2 text-sm text-slate-600">
          Bar size
          <select
            value={barSize ?? ''}
            onChange={(event) =>
              setBarSize(run.bar_sizes.find((size) => size === event.target.value) ?? null)
            }
            className="rounded border border-slate-300 px-2 py-1 text-sm text-slate-900"
          >
            <option value="">All</option>
            {run.bar_sizes.map((size) => (
              <option key={size} value={size}>
                {BAR_SIZE_LABELS[size]}
              </option>
            ))}
          </select>
        </label>
      }
    >
      <p className="px-4 pt-3 text-sm text-slate-500">
        Ranked by the return in the selection period. The test period shows whether a good result
        also held on days that were not used for the ranking.
      </p>
      <div className="overflow-x-auto">
        <table className="mt-3 w-full min-w-[1000px] border-collapse text-sm">
          <thead className="bg-slate-50">
            <tr className="border-t border-slate-200">
              <th colSpan={3} />
              {SEGMENTS.map((segment) => (
                <th
                  key={segment}
                  scope="colgroup"
                  colSpan={SEGMENT_COLUMNS.length}
                  className={`${HEADER_CELL_CLASS} border-l border-slate-200`}
                >
                  {SEGMENT_LABELS[segment]}
                </th>
              ))}
            </tr>
            <tr className="border-b border-slate-200">
              <th className={HEADER_CELL_CLASS}>Rank</th>
              <th className={HEADER_CELL_CLASS}>Preset</th>
              <th className={HEADER_CELL_CLASS}>Bar size</th>
              {SEGMENTS.map((segment) =>
                SEGMENT_COLUMNS.map((column, index) => (
                  <th
                    key={`${segment}-${column}`}
                    className={`${HEADER_CELL_CLASS} text-right ${index === 0 ? 'border-l border-slate-200' : ''}`}
                  >
                    {column}
                  </th>
                )),
              )}
            </tr>
          </thead>
          <tbody>
            {ranked.map(({ combination, rank }) => (
              <tr
                key={`${combination.preset_key}-${combination.bar_size}`}
                className="border-b border-slate-100 hover:bg-slate-50"
              >
                <td className="px-2 py-3 tabular-nums text-slate-500">
                  {combination.selection === null ? '—' : rank}
                </td>
                <td className="px-2 py-3 font-semibold">
                  <CombinationName runId={run.id} combination={combination} />
                </td>
                <td className="whitespace-nowrap px-2 py-3 text-slate-700">
                  {BAR_SIZE_LABELS[combination.bar_size]}
                </td>
                <SegmentCells
                  figures={combination.selection}
                  comparison={comparison(combination.bar_size, 'selection')}
                />
                <SegmentCells
                  figures={combination.test}
                  comparison={comparison(combination.bar_size, 'test')}
                />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** One run: its settings, the limits of its results and all combinations. */
export function BacktestRunPage() {
  const { runId = '' } = useParams<{ runId: string }>();
  const { data: run, isError, error, refetch, isFetching } = useBacktest(runId);

  return (
    <section className="flex flex-col gap-6">
      <Link to="/backtests" className="text-sm text-emerald-700 hover:underline">
        ← Backtests
      </Link>
      {run && (
        <>
          <Header run={run} />
          <aside
            aria-label="Limits of these results"
            className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
          >
            <h2 className="font-semibold">Limits of these results</h2>
            <ul className="mt-2 list-disc pl-5">
              {run.limits.map((limit) => (
                <li key={limit}>{limit}</li>
              ))}
            </ul>
            <CoverageGaps run={run} />
          </aside>
          <CombinationsCard run={run} />
        </>
      )}
      {!run && isError && (
        <QueryErrorState
          title="Backtest unavailable"
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      )}
      {!run && !isError && (
        <p role="status" className="text-slate-500">
          Loading backtest…
        </p>
      )}
    </section>
  );
}
