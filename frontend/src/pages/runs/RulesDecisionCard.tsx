import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { formatPercent, formatTooltipDate } from '../../lib/format';
import { orderOutcome, parseRulesRun } from '../../lib/rulesRun';
import type {
  OrderOutcome,
  RulesAction,
  RulesCondition,
  RulesConditionKey,
  RulesRun,
  RulesStock,
} from '../../lib/rulesRun';
import type { AIPortfolioEvent } from '../../types/api';
import { RunCard } from './RunCard';

const HEAD_ROW_CLASS =
  'border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500';
const SECTION_CLASS = 'mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500';

const ACTION_BADGES: Record<RulesAction, { label: string; className: string }> = {
  bought: { label: 'Bought', className: 'bg-emerald-100 text-emerald-800' },
  kept: { label: 'Kept', className: 'bg-slate-100 text-slate-700' },
  sold: { label: 'Sold', className: 'bg-red-100 text-red-800' },
};

function decisionBadge(
  action: RulesAction,
  outcome: OrderOutcome,
): { label: string; className: string } {
  if (outcome === 'placed') return ACTION_BADGES[action];
  const order = action === 'sold' ? 'Sale' : 'Purchase';
  return {
    label: outcome === 'held_back' ? `${order} held back` : `${order} not executed`,
    className: 'bg-amber-100 text-amber-800',
  };
}

const price = (value: number | null) => (value === null ? 'missing' : value.toFixed(2));
const change = (value: number | null) => (value === null ? 'missing' : formatPercent(value));

const CONDITION_TEXTS: Record<RulesConditionKey, (condition: RulesCondition) => string> = {
  close_above_sma200: (c) => `Close ${price(c.value)}, SMA200 ${price(c.reference)}`,
  sma50_above_sma200: (c) => `SMA50 ${price(c.value)}, SMA200 ${price(c.reference)}`,
  sma200_not_falling: (c) => `SMA200 over 20 days: ${change(c.value)}`,
  macd_histogram_positive: (c) => `MACD histogram ${price(c.value)}`,
  rsi_above_50: (c) => `RSI ${price(c.value)}`,
  above_close_120_days_ago: (c) => `Close over 120 days: ${change(c.value)}`,
};

function Conditions({ conditions }: { conditions: readonly RulesCondition[] }) {
  if (conditions.length === 0) return <span className="text-slate-500">—</span>;
  return (
    <ul className="m-0 flex list-none flex-col gap-0.5 p-0 text-xs">
      {conditions.map((condition) => (
        <li key={condition.key} className="flex gap-1.5 whitespace-nowrap tabular-nums">
          <span
            role="img"
            aria-label={condition.passed ? 'Passed' : 'Not passed'}
            className={condition.passed ? 'text-emerald-700' : 'text-red-700'}
          >
            {condition.passed ? '✓' : '✗'}
          </span>
          {CONDITION_TEXTS[condition.key](condition)}
        </li>
      ))}
    </ul>
  );
}

function AssetLink({ ticker }: { ticker: string }) {
  return (
    <Link to={`/assets/${ticker}`} className="font-semibold text-emerald-700 hover:underline">
      {ticker}
    </Link>
  );
}

function DecisionsTable({ event, run }: { event: AIPortfolioEvent; run: RulesRun }) {
  const decided = run.stocks.flatMap((stock) =>
    stock.action === null ? [] : [{ stock, action: stock.action }],
  );
  if (decided.length === 0) {
    return (
      <p className="text-sm text-slate-500">
        No stock was held and none qualified, so the money stays in cash.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[860px] border-collapse text-sm">
        <thead>
          <tr className={HEAD_ROW_CLASS}>
            <th className="px-4 py-3">Ticker</th>
            <th className="px-4 py-3">Decision</th>
            <th className="px-4 py-3 text-right">Rank</th>
            <th className="px-4 py-3 text-right">Target weight</th>
            <th className="px-4 py-3">Indicators</th>
            <th className="px-4 py-3">Reason</th>
          </tr>
        </thead>
        <tbody>
          {decided.map(({ stock, action }) => {
            const badge = decisionBadge(action, orderOutcome(event, stock.ticker, action));
            return (
              <tr key={stock.ticker} className="border-b border-slate-100 align-top">
                <td className="px-4 py-3">
                  <AssetLink ticker={stock.ticker} />
                </td>
                <td className="px-4 py-3">
                  <span
                    className={`inline-flex whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${badge.className}`}
                  >
                    {badge.label}
                  </span>
                </td>
                <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                  {stock.rank ?? '—'}
                </td>
                <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                  {formatPercent(stock.weight, 1)}
                </td>
                <td className="px-4 py-3 text-slate-700">
                  <Conditions conditions={stock.conditions} />
                </td>
                <td className="px-4 py-3 text-slate-600">{stock.reason ?? '—'}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function CheckResult({ passed }: { passed: boolean | null }) {
  if (passed === null) return <span className="text-slate-500">—</span>;
  return passed ? (
    <span className="text-emerald-700">Passed</span>
  ) : (
    <span className="text-red-700">Not passed</span>
  );
}

function RankingTable({ stocks }: { stocks: readonly RulesStock[] }) {
  return (
    <div className="mt-3 max-h-96 overflow-auto">
      <table aria-label="Ranking" className="w-full min-w-[560px] border-collapse text-sm">
        <thead>
          <tr className={HEAD_ROW_CLASS}>
            <th className="px-4 py-2 text-right">Rank</th>
            <th className="px-4 py-2">Ticker</th>
            <th className="px-4 py-2 text-right">Return used for ranking</th>
            <th className="px-4 py-2">Trend check</th>
            <th className="px-4 py-2">Confirmation check</th>
          </tr>
        </thead>
        <tbody>
          {stocks.map((stock) => (
            <tr key={stock.ticker} className="border-b border-slate-100">
              <td className="px-4 py-2 text-right tabular-nums text-slate-700">{stock.rank}</td>
              <td className="px-4 py-2">
                <AssetLink ticker={stock.ticker} />
              </td>
              <td className="px-4 py-2 text-right tabular-nums text-slate-700">
                {stock.score === null ? '—' : formatPercent(stock.score, 1)}
              </td>
              <td className="px-4 py-2">
                <CheckResult passed={stock.trendPassed} />
              </td>
              <td className="px-4 py-2">
                <CheckResult passed={stock.confirmationPassed} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

function RulesDecision({ event, run }: { event: AIPortfolioEvent; run: RulesRun }) {
  const usesIndicators = run.ruleVersion === 'with_indicators';
  const invested = run.stocks.reduce((total, stock) => total + stock.weight, 0);
  const ranked = run.stocks.filter((stock) => stock.rank !== null);
  return (
    <div className="flex flex-col gap-4 p-4">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
        <Fact label="Rules">{usesIndicators ? 'With indicators' : 'Without indicators'}</Fact>
        <Fact label="Closes up to">{formatTooltipDate(run.decisionDay)}</Fact>
        <Fact label="Ranked stocks">
          {run.rankedStocks} of {run.eligibleStocks}
        </Fact>
        <Fact label="Positions">{run.positions}</Fact>
        <Fact label="Sold below rank">{run.rankLimit}</Fact>
        <Fact label="Planned cash">{formatPercent(Math.max(0, 1 - invested), 1)}</Fact>
      </dl>
      {!usesIndicators && (
        <p className="text-sm text-slate-500">
          These rules do not use the indicators. They are shown for information only.
        </p>
      )}
      <div>
        <h3 className={SECTION_CLASS}>Decisions</h3>
        <DecisionsTable event={event} run={run} />
      </div>
      <details>
        <summary className="cursor-pointer text-sm font-medium text-emerald-700">
          Full ranking ({ranked.length} stocks)
        </summary>
        <RankingTable stocks={ranked} />
      </details>
    </div>
  );
}

/** What the fixed rules decided in a rebalance: each stock with rank, indicators and reason. */
export function RulesDecisionCard({ event }: { event: AIPortfolioEvent }) {
  const run = parseRulesRun(event.result_payload);
  return (
    <RunCard title="Decision by the rules">
      {run === null ? (
        <p className="p-6 text-slate-500">
          {event.result_payload === null
            ? 'No decision recorded for this run.'
            : 'The recorded decision could not be read.'}
        </p>
      ) : (
        <RulesDecision event={event} run={run} />
      )}
    </RunCard>
  );
}
