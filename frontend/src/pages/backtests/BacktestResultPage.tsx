import { useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  BACKTEST_TRADES_PAGE_SIZE,
  useBacktestResult,
  useBacktestTrades,
} from '../../api/backtests';
import { BUTTON_CLASS, Card, TH_CLASS } from '../../components/Card';
import { Pagination } from '../../components/Pagination';
import { QueryErrorState } from '../../components/QueryErrorState';
import { EChart } from '../../components/charts/EChart';
import { formatCurrency, formatPercent, formatQuantity, formatTooltipDate } from '../../lib/format';
import type { BacktestResult, BacktestSegmentResult, BacktestTrade } from '../../types/api';
import { signClass } from '../orchestrators/orchestratorUi';
import {
  BAR_SIZE_LABELS,
  SEGMENT_LABELS,
  SignedReturn,
  formatHoldingTime,
} from './backtestUi';
import { buildBacktestValueOption } from './backtestValueOption';

const NUMBER_CELL_CLASS = 'px-4 py-3 text-right tabular-nums text-slate-700';

/** `format(value)`, or a dash for a figure that cannot be computed. */
function orDash(value: number | null, format: (value: number) => string): string {
  return value === null ? '—' : format(value);
}

const FIGURE_ROWS: readonly {
  readonly label: string;
  readonly render: (segment: BacktestSegmentResult) => ReactNode;
}[] = [
  { label: 'Return', render: ({ figures }) => <SignedReturn value={figures.total_return} /> },
  {
    label: 'Return of holding these stocks',
    render: ({ comparison }) => <SignedReturn value={comparison.equal_weight?.total_return} />,
  },
  {
    label: 'Return of holding SPY',
    render: ({ comparison }) => <SignedReturn value={comparison.market?.total_return} />,
  },
  {
    label: 'Difference to holding these stocks',
    render: ({ excess }) => <SignedReturn value={excess} />,
  },
  { label: 'Max drawdown', render: ({ figures }) => formatPercent(figures.max_drawdown) },
  {
    label: 'Max drawdown of holding these stocks',
    render: ({ comparison }) => orDash(comparison.equal_weight?.max_drawdown ?? null, formatPercent),
  },
  { label: 'Closed trades', render: ({ figures }) => figures.closed_trades },
  {
    label: 'Winning trades',
    render: ({ figures }) => orDash(figures.winner_share, (share) => formatPercent(share, 0)),
  },
  {
    label: 'Average trade',
    render: ({ figures }) => orDash(figures.average_trade_bps, (bps) => `${bps.toFixed(1)} bps`),
  },
  {
    label: 'Profit factor',
    render: ({ figures }) => orDash(figures.profit_factor, (factor) => factor.toFixed(2)),
  },
  {
    label: 'Median holding time',
    render: ({ figures }) => orDash(figures.median_holding_seconds, formatHoldingTime),
  },
  {
    label: 'Time invested',
    render: ({ figures }) =>
      orDash(figures.time_invested_share, (share) => formatPercent(share, 0)),
  },
  { label: 'Fees and slippage', render: ({ figures }) => formatCurrency(figures.total_cost) },
  { label: 'Open positions at the end', render: ({ figures }) => figures.open_positions },
  {
    label: 'Stopped by the drawdown limit',
    render: ({ figures }) =>
      figures.drawdown_stopped_at === null
        ? 'No'
        : new Date(figures.drawdown_stopped_at).toLocaleString(),
  },
];

function FiguresCard({ result }: { result: BacktestResult }) {
  return (
    <Card title="Figures">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50">
              <th className={TH_CLASS}>Figure</th>
              {result.segments.map((segment) => (
                <th key={segment.segment} className={`${TH_CLASS} text-right`}>
                  {SEGMENT_LABELS[segment.segment]}
                  <span className="block font-normal normal-case">
                    {formatTooltipDate(segment.first_day)} – {formatTooltipDate(segment.last_day)}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {FIGURE_ROWS.map(({ label, render }) => (
              <tr key={label} className="border-b border-slate-100">
                <th scope="row" className="px-4 py-2 text-left font-normal text-slate-700">
                  {label}
                </th>
                {result.segments.map((segment) => (
                  <td
                    key={segment.segment}
                    className="px-4 py-2 text-right tabular-nums text-slate-900"
                  >
                    {render(segment)}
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

function StocksCard({
  segment,
  selected,
  onSelect,
}: {
  segment: BacktestSegmentResult;
  selected: string | null;
  onSelect: (ticker: string | null) => void;
}) {
  return (
    <Card title="Stocks">
      {segment.stocks.length === 0 ? (
        <p className="p-6 text-slate-500">No trades in this period.</p>
      ) : (
        <div className="max-h-96 overflow-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50">
                <th className={TH_CLASS}>Stock</th>
                <th className={`${TH_CLASS} text-right`}>Closed trades</th>
                <th className={`${TH_CLASS} text-right`}>Winners</th>
                <th className={`${TH_CLASS} text-right`}>Result</th>
              </tr>
            </thead>
            <tbody>
              {segment.stocks.map((stock) => (
                <tr
                  key={stock.ticker}
                  className={`border-b border-slate-100 ${stock.ticker === selected ? 'bg-emerald-50' : ''}`}
                >
                  <td className="px-4 py-3">
                    <button
                      type="button"
                      aria-pressed={stock.ticker === selected}
                      onClick={() => onSelect(stock.ticker === selected ? null : stock.ticker)}
                      className="font-semibold text-emerald-700 hover:underline"
                    >
                      {stock.ticker}
                    </button>
                  </td>
                  <td className={NUMBER_CELL_CLASS}>{stock.closed_trades}</td>
                  <td className={NUMBER_CELL_CLASS}>{stock.winners}</td>
                  <td className={`${NUMBER_CELL_CLASS} ${signClass(stock.profit)}`}>
                    {formatCurrency(stock.profit)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function TradeRow({ trade }: { trade: BacktestTrade }) {
  return (
    <tr className="border-b border-slate-100 align-top">
      <td className="px-4 py-3 font-semibold text-slate-900">{trade.ticker}</td>
      <td className={NUMBER_CELL_CLASS}>{formatQuantity(trade.quantity)}</td>
      <td className="px-4 py-3 text-slate-700">
        {new Date(trade.entry_at).toLocaleString()} at {formatCurrency(trade.entry_price)}
        <span className="block text-xs text-slate-500">{trade.entry_reason}</span>
      </td>
      <td className="px-4 py-3 text-slate-700">
        {trade.exit_at === null || trade.exit_price === null ? (
          'Still open at the end'
        ) : (
          <>
            {new Date(trade.exit_at).toLocaleString()} at {formatCurrency(trade.exit_price)}
            <span className="block text-xs text-slate-500">{trade.exit_reason}</span>
          </>
        )}
      </td>
      <td className={NUMBER_CELL_CLASS}>{formatCurrency(trade.cost)}</td>
      <td className={`${NUMBER_CELL_CLASS} font-medium ${signClass(trade.profit)}`}>
        {formatCurrency(trade.profit)}
      </td>
    </tr>
  );
}

function TradesCard({
  runId,
  resultId,
  ticker,
  onShowAll,
}: {
  runId: string;
  resultId: string;
  ticker: string | null;
  onShowAll: () => void;
}) {
  const [page, setPage] = useState(0);
  const trades = useBacktestTrades({ runId, resultId, ticker, page });

  return (
    <Card
      title={ticker === null ? 'Trades' : `Trades of ${ticker}`}
      actions={
        ticker !== null && (
          <button type="button" onClick={onShowAll} className={BUTTON_CLASS}>
            Show all stocks
          </button>
        )
      }
    >
      {trades.isPending && (
        <p role="status" className="p-6 text-slate-500">
          Loading trades…
        </p>
      )}
      {trades.isError && (
        <QueryErrorState
          className="m-4"
          title="Trades unavailable"
          error={trades.error}
          onRetry={() => void trades.refetch()}
          retrying={trades.isFetching}
        />
      )}
      {trades.data && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[800px] border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50">
                  <th className={TH_CLASS}>Stock</th>
                  <th className={`${TH_CLASS} text-right`}>Shares</th>
                  <th className={TH_CLASS}>Entry</th>
                  <th className={TH_CLASS}>Exit</th>
                  <th className={`${TH_CLASS} text-right`}>Costs</th>
                  <th className={`${TH_CLASS} text-right`}>Result</th>
                </tr>
              </thead>
              <tbody>
                {trades.data.items.map((trade) => (
                  <TradeRow key={trade.id} trade={trade} />
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={page}
            pageSize={BACKTEST_TRADES_PAGE_SIZE}
            total={trades.data.total}
            onPageChange={setPage}
            label="trades"
          />
        </>
      )}
    </Card>
  );
}

function ResultView({ result, resultId }: { result: BacktestResult; resultId: string }) {
  const [shownId, setShownId] = useState(resultId);
  const [ticker, setTicker] = useState<string | null>(null);
  const option = useMemo(() => buildBacktestValueOption(result), [result]);
  const segment = result.segments.find(({ figures }) => figures.id === shownId);

  return (
    <>
      <h1 className="text-2xl font-bold tracking-tight text-slate-900">
        {result.preset_name} · {BAR_SIZE_LABELS[result.bar_size]}
      </h1>
      <Card title="Daily value">
        <div className="p-4">
          <EChart
            option={option}
            height={340}
            ariaLabel={`Daily value of ${result.preset_name} against holding the stocks and SPY`}
          />
          <p className="mt-2 text-xs text-slate-500">
            Each period starts with {formatCurrency(result.initial_capital)}.
          </p>
        </div>
      </Card>
      <FiguresCard result={result} />
      <div role="group" aria-label="Period of stocks and trades" className="flex gap-2">
        {result.segments.map(({ segment: name, figures }) => (
          <button
            key={figures.id}
            type="button"
            aria-pressed={figures.id === shownId}
            onClick={() => {
              setShownId(figures.id);
              setTicker(null);
            }}
            className={`${BUTTON_CLASS} aria-pressed:border-emerald-500 aria-pressed:bg-emerald-50 aria-pressed:text-emerald-800`}
          >
            {SEGMENT_LABELS[name]}
          </button>
        ))}
      </div>
      {segment && (
        <>
          <StocksCard segment={segment} selected={ticker} onSelect={setTicker} />
          <TradesCard
            // Another period or stock starts again on the first page.
            key={`${shownId}-${ticker ?? ''}`}
            runId={result.run_id}
            resultId={shownId}
            ticker={ticker}
            onShowAll={() => setTicker(null)}
          />
        </>
      )}
    </>
  );
}

/** One combination of a run: both periods' figures, daily value, stocks and trades. */
export function BacktestResultPage() {
  const { runId = '', resultId = '' } = useParams<{ runId: string; resultId: string }>();
  const { data: result, isError, error, refetch, isFetching } = useBacktestResult(runId, resultId);

  return (
    <section className="flex flex-col gap-6">
      <Link to={`/backtests/${runId}`} className="text-sm text-emerald-700 hover:underline">
        ← All combinations
      </Link>
      {result && <ResultView key={resultId} result={result} resultId={resultId} />}
      {!result && isError && (
        <QueryErrorState
          title="Result unavailable"
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      )}
      {!result && !isError && (
        <p role="status" className="text-slate-500">
          Loading result…
        </p>
      )}
    </section>
  );
}
