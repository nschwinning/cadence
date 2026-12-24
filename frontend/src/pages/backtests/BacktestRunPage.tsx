import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useBacktest } from '../../api/backtests';
import { Card } from '../../components/Card';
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
import { BackToBacktests, Fact, ResultLimits, RunHeader } from './backtestRunParts';
import { BAR_SIZE_LABELS, SEGMENT_LABELS, SignedReturn } from './backtestUi';

/** Narrower than the shared table header, so both periods fit side by side. */
const HEADER_CELL_CLASS =
  'px-2 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-500';
const NUMBER_CELL_CLASS = 'px-2 py-3 text-right tabular-nums text-slate-700';

function Header({ run }: { run: BacktestRun }) {
  return (
    <RunHeader title="Backtest" run={run}>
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
    </RunHeader>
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
      <BackToBacktests />
      {run && (
        <>
          <Header run={run} />
          <ResultLimits limits={run.limits} coverage={run.coverage} />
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
