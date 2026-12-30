import { useMemo } from 'react';
import type { ReactNode } from 'react';
import { useParams } from 'react-router-dom';
import { usePortfolioBacktest } from '../../api/backtests';
import { Card, TH_CLASS } from '../../components/Card';
import { QueryErrorState } from '../../components/QueryErrorState';
import { EChart } from '../../components/charts/EChart';
import { formatCurrency, formatPercent, formatTooltipDate } from '../../lib/format';
import { UNIVERSE_NAMES } from '../../lib/universes';
import type {
  PortfolioBacktestRun,
  PortfolioDecisionCheck,
  PortfolioFigures,
  PortfolioIndicatorEffect,
  PortfolioMeasure,
  PortfolioScheduleFigures,
  PortfolioSeries,
  UniverseKey,
} from '../../types/api';
import { BackToBacktests, Fact, ResultLimits, RunHeader } from './backtestRunParts';
import { SignedReturn } from './backtestUi';
import { PORTFOLIO_SERIES_NAMES, UNIVERSE_FUNDS } from './portfolioBacktestUi';
import { buildPortfolioValueOption } from './portfolioValueOption';

const NUMBER_CELL_CLASS = 'whitespace-nowrap px-3 py-2 text-right tabular-nums text-slate-900';
const ROW_HEADER_CLASS = 'whitespace-nowrap px-4 py-2 text-left font-normal text-slate-700';
const NUMBER_HEADER_CLASS =
  'px-3 py-3 text-right text-xs font-semibold uppercase tracking-wide text-slate-500';

const MEASURE_LABELS: Readonly<Record<PortfolioMeasure, string>> = {
  total_return: 'Return',
  first_half_return: 'First half',
  second_half_return: 'Second half',
  max_drawdown: 'Largest drawdown',
};

function CheckRow({ check }: { check: PortfolioDecisionCheck }) {
  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-1 border-b border-slate-100 px-4 py-3 last:border-b-0">
      <span
        className={`w-24 shrink-0 rounded-full px-2.5 py-0.5 text-center text-xs font-medium ${
          check.passed ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-800'
        }`}
      >
        {check.passed ? 'Passed' : 'Not passed'}
      </span>
      <div className="min-w-0 flex-1 text-sm">
        <p className="text-slate-900">
          {check.number}. {check.description}
        </p>
        {check.comparisons.map((row) => (
          <p
            key={`${row.measure}-${row.series}`}
            className="mt-0.5 text-xs tabular-nums text-slate-500"
          >
            {MEASURE_LABELS[row.measure]}: {PORTFOLIO_SERIES_NAMES[row.series]}{' '}
            {formatPercent(row.value)}, {PORTFOLIO_SERIES_NAMES[row.reference_series]}{' '}
            {formatPercent(row.reference_value)}
          </p>
        ))}
      </div>
    </li>
  );
}

function ChecksCard({
  checks,
  isDefault,
}: {
  checks: readonly PortfolioDecisionCheck[];
  isDefault: boolean;
}) {
  const passed = checks.filter((check) => check.passed).length;
  return (
    <Card
      title="Decision checks"
      actions={
        <span className="text-sm text-slate-600">
          {passed} of {checks.length} passed
        </span>
      }
    >
      {!isDefault && (
        <p role="note" className="border-b border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          This run does not use the default settings. Only a run with default settings counts for
          the decision about live portfolios.
        </p>
      )}
      <ul>
        {checks.map((check) => (
          <CheckRow key={check.number} check={check} />
        ))}
      </ul>
    </Card>
  );
}

function signed(value: number, text: string): string {
  return value > 0 ? `+${text}` : text;
}

const EFFECT_ROWS: readonly {
  readonly label: string;
  readonly key: keyof PortfolioIndicatorEffect;
  readonly unit: 'percent' | 'usd';
}[] = [
  { label: 'Return', key: 'total_return', unit: 'percent' },
  { label: 'Largest drawdown', key: 'max_drawdown', unit: 'percent' },
  { label: 'Yearly volatility', key: 'yearly_volatility', unit: 'percent' },
  { label: 'Yearly turnover', key: 'yearly_turnover', unit: 'percent' },
  { label: 'Costs', key: 'total_cost', unit: 'usd' },
];

function EffectCard({
  effect,
  series,
}: {
  effect: PortfolioIndicatorEffect;
  series: readonly PortfolioSeries[];
}) {
  const main = series.find((entry) => entry.series === 'main')?.figures;
  const without = series.find((entry) => entry.series === 'without_indicators')?.figures;
  if (!main || !without) return null;
  return (
    <Card title="Effect of the indicators">
      <p className="px-4 pt-3 text-sm text-slate-500">
        For information, not a check. Differences are main minus without indicators.
      </p>
      <div className="overflow-x-auto">
        <table aria-label="Effect of the indicators" className="mt-3 w-full border-collapse text-sm">
          <thead>
            <tr className="border-y border-slate-200 bg-slate-50">
              <th className={TH_CLASS}>Figure</th>
              <th className={NUMBER_HEADER_CLASS}>Main</th>
              <th className={NUMBER_HEADER_CLASS}>Without indicators</th>
              <th className={NUMBER_HEADER_CLASS}>Difference</th>
            </tr>
          </thead>
          <tbody>
            {EFFECT_ROWS.map(({ label, key, unit }) => {
              const format = unit === 'percent' ? formatPercent : formatCurrency;
              const difference =
                unit === 'percent'
                  ? `${(effect[key] * 100).toFixed(2)} pp`
                  : formatCurrency(effect[key]);
              return (
                <tr key={key} className="border-b border-slate-100">
                  <th scope="row" className={ROW_HEADER_CLASS}>
                    {label}
                  </th>
                  <td className={NUMBER_CELL_CLASS}>{format(main[key])}</td>
                  <td className={NUMBER_CELL_CLASS}>{format(without[key])}</td>
                  <td className={NUMBER_CELL_CLASS}>{signed(effect[key], difference)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

const FIGURE_COLUMNS: readonly {
  readonly label: string;
  readonly render: (figures: PortfolioFigures) => ReactNode;
}[] = [
  { label: 'Return', render: (figures) => <SignedReturn value={figures.total_return} /> },
  { label: 'Yearly', render: (figures) => <SignedReturn value={figures.yearly_return} /> },
  { label: 'Drawdown', render: (figures) => formatPercent(figures.max_drawdown) },
  { label: 'Volatility', render: (figures) => formatPercent(figures.yearly_volatility) },
  { label: 'First half', render: (figures) => <SignedReturn value={figures.first_half_return} /> },
  { label: 'Second half', render: (figures) => <SignedReturn value={figures.second_half_return} /> },
  { label: 'Positions', render: (figures) => figures.average_positions.toFixed(1) },
  { label: 'Cash', render: (figures) => formatPercent(figures.average_cash_share) },
  { label: 'Turnover', render: (figures) => formatPercent(figures.yearly_turnover) },
  { label: 'Orders', render: (figures) => figures.orders },
  { label: 'Costs', render: (figures) => formatCurrency(figures.total_cost) },
];

const VERSION_NAMES: Readonly<Record<PortfolioScheduleFigures['version'], string>> = {
  with_indicators: 'With indicators',
  without_indicators: 'Without indicators',
};

const SCHEDULE_COLUMNS: readonly {
  readonly label: string;
  readonly render: (row: PortfolioScheduleFigures) => ReactNode;
}[] = [
  { label: 'Return', render: ({ figures }) => <SignedReturn value={figures.total_return} /> },
  { label: 'Yearly', render: ({ figures }) => <SignedReturn value={figures.yearly_return} /> },
  { label: 'Drawdown', render: ({ figures }) => formatPercent(figures.max_drawdown) },
  {
    label: 'First half',
    render: ({ figures }) => <SignedReturn value={figures.first_half_return} />,
  },
  {
    label: 'Second half',
    render: ({ figures }) => <SignedReturn value={figures.second_half_return} />,
  },
  { label: 'Turnover', render: ({ figures }) => formatPercent(figures.yearly_turnover) },
  { label: 'Orders', render: ({ figures }) => figures.orders },
  { label: 'Costs', render: ({ figures }) => formatCurrency(figures.total_cost) },
  {
    label: 'Return at 10 bps',
    render: ({ higher_cost_return }) => <SignedReturn value={higher_cost_return} />,
  },
];

function SchedulesCard({ schedules }: { schedules: readonly PortfolioScheduleFigures[] }) {
  if (schedules.length === 0) return null;
  return (
    <Card title="Monthly, weekly and daily rebalancing">
      <p className="px-4 pt-3 text-sm text-slate-500">
        For information, not a check; the checks use monthly rebalancing. Comparing several
        schedules makes a lucky result more likely. Another schedule is only worth considering if it
        returned more than the monthly one of the same version in both halves of the period and at
        10 bps slippage.
      </p>
      <div className="overflow-x-auto">
        <table
          aria-label="Monthly, weekly and daily rebalancing"
          className="mt-3 w-full border-collapse text-sm"
        >
          <thead>
            <tr className="border-y border-slate-200 bg-slate-50">
              <th className={TH_CLASS}>Version and schedule</th>
              {SCHEDULE_COLUMNS.map(({ label }) => (
                <th key={label} className={NUMBER_HEADER_CLASS}>
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {schedules.map((row) => (
              <tr
                key={`${row.version}-${row.schedule}`}
                className="border-b border-slate-100 hover:bg-slate-50"
              >
                <th scope="row" className={ROW_HEADER_CLASS}>
                  {VERSION_NAMES[row.version]}, {row.schedule}
                </th>
                {SCHEDULE_COLUMNS.map(({ label, render }) => (
                  <td key={label} className={NUMBER_CELL_CLASS}>
                    {render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function FiguresCard({ series }: { series: readonly PortfolioSeries[] }) {
  return (
    <Card title="Figures">
      <p className="px-4 pt-3 text-sm text-slate-500">
        Drawdown is the largest loss from a peak. Volatility and turnover are per year; positions
        and cash are averages. The main variant is the one that counts, whichever did best.
      </p>
      <div className="overflow-x-auto">
        <table aria-label="Figures" className="mt-3 w-full border-collapse text-sm">
          <thead>
            <tr className="border-y border-slate-200 bg-slate-50">
              <th className={TH_CLASS}>Series</th>
              {FIGURE_COLUMNS.map(({ label }) => (
                <th key={label} className={NUMBER_HEADER_CLASS}>
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {series.map((entry) => (
              <tr key={entry.series} className="border-b border-slate-100 hover:bg-slate-50">
                <th scope="row" className={ROW_HEADER_CLASS}>
                  {PORTFOLIO_SERIES_NAMES[entry.series]}
                </th>
                {FIGURE_COLUMNS.map(({ label, render }) => (
                  <td key={label} className={NUMBER_CELL_CLASS}>
                    {render(entry.figures)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function YearsCard({ series }: { series: readonly PortfolioSeries[] }) {
  const years = series[0]?.figures.years ?? [];
  return (
    <Card title="Returns per calendar year">
      {years.some((year) => year.is_partial) && (
        <p className="px-4 pt-3 text-sm text-slate-500">
          Years marked with * are only partly covered.
        </p>
      )}
      <div className="overflow-x-auto">
        <table
          aria-label="Returns per calendar year"
          className="mt-3 w-full border-collapse text-sm"
        >
          <thead>
            <tr className="border-y border-slate-200 bg-slate-50">
              <th className={TH_CLASS}>Series</th>
              {years.map(({ year, is_partial }) => (
                <th key={year} className={NUMBER_HEADER_CLASS}>
                  {year}
                  {is_partial && '*'}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {series.map((entry) => (
              <tr key={entry.series} className="border-b border-slate-100 hover:bg-slate-50">
                <th scope="row" className={ROW_HEADER_CLASS}>
                  {PORTFOLIO_SERIES_NAMES[entry.series]}
                </th>
                {entry.figures.years.map(({ year, total_return }) => (
                  <td key={year} className={NUMBER_CELL_CLASS}>
                    <SignedReturn value={total_return} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ValuesCard({
  series,
  universe,
}: {
  series: readonly PortfolioSeries[];
  universe: UniverseKey;
}) {
  const option = useMemo(() => buildPortfolioValueOption(series), [series]);
  return (
    <Card title="Value over time">
      <div className="p-4">
        <EChart
          option={option}
          height={400}
          ariaLabel={`Value of the variants, equal weights and ${UNIVERSE_FUNDS[universe]} over time`}
        />
        <p className="mt-2 text-sm text-slate-500">
          The two series at 10 bps slippage run close to their originals and are only in the tables.
        </p>
      </div>
    </Card>
  );
}

function RunDetails({ run }: { run: PortfolioBacktestRun }) {
  const { settings, result } = run;
  return (
    <>
      <RunHeader title="Portfolio backtest" run={run}>
        <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-5">
          <Fact label="Universe">{UNIVERSE_NAMES[run.universe]}</Fact>
          <Fact label="Period">
            {formatTooltipDate(run.start)} – {formatTooltipDate(run.end)}
          </Fact>
          <Fact label="Capital">{formatCurrency(settings.initial_capital)}</Fact>
          <Fact label="Costs per order">
            {settings.costs.fee_bps} bps fee, {settings.costs.slippage_bps} bps slippage
          </Fact>
          <Fact label="Price source">{settings.feed.toUpperCase()}</Fact>
        </dl>
        <details className="mt-4 text-sm text-slate-700">
          <summary className="cursor-pointer font-medium">{run.stock_count} stocks</summary>
          <p className="mt-2">{settings.stocks.map((stock) => stock.ticker).join(', ')}</p>
        </details>
      </RunHeader>
      {result && (
        <>
          <ResultLimits limits={run.limits} coverage={run.coverage} />
          <ChecksCard checks={result.checks} isDefault={settings.is_default} />
          <EffectCard effect={result.indicator_effect} series={result.series} />
          <SchedulesCard schedules={result.schedules} />
          <FiguresCard series={result.series} />
          <YearsCard series={result.series} />
          <ValuesCard series={result.series} universe={run.universe} />
        </>
      )}
    </>
  );
}

/** One portfolio run: its progress, then the checks, figures and values of its variants. */
export function PortfolioBacktestPage() {
  const { runId = '' } = useParams<{ runId: string }>();
  const { data: run, isError, error, refetch, isFetching } = usePortfolioBacktest(runId);

  return (
    <section className="flex flex-col gap-6">
      <BackToBacktests />
      {run && <RunDetails run={run} />}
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
