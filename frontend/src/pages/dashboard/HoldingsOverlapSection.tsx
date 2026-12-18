import { Link } from 'react-router-dom';
import type { DashboardHoldingsOverlap } from '../../types/api';
import { formatCurrency, formatPercent } from '../../lib/format';

const CARD_CLASS = 'rounded-lg border border-slate-200 bg-white shadow-sm';
const LINK_CLASS =
  'font-medium text-emerald-700 hover:text-emerald-800 hover:underline focus:outline-none focus:ring-1 focus:ring-emerald-500';

function PortfolioLink({ id, label }: { id: string; label: string }) {
  return (
    <Link to={`/portfolios/${id}`} className={LINK_CLASS}>
      {label}
    </Link>
  );
}

/**
 * Current-holdings overlap between the active AI portfolios: a ranked pair list
 * (server order, most similar first) and the names held by at least two of them.
 */
export function HoldingsOverlapSection({ data }: { data: DashboardHoldingsOverlap }) {
  if (data.invested_portfolio_count < 2) {
    return (
      <div className={CARD_CLASS}>
        <p className="p-6 text-slate-500" data-testid="holdings-overlap-empty">
          Overlap needs at least two AI portfolios with positions.
        </p>
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
      <div className={CARD_CLASS}>
        <div className="border-b border-slate-200 p-4">
          <h3 className="text-lg font-semibold text-slate-900">Portfolio overlap</h3>
          <p className="text-sm text-slate-500">
            Share of holdings by weight two portfolios have in common.
          </p>
        </div>
        <ul className="divide-y divide-slate-100" aria-label="Portfolio overlap">
          {data.pairs.map((pair) => {
            const pct = Math.min(Math.max(pair.overlap, 0), 1) * 100;
            return (
              <li
                key={`${pair.a_id}-${pair.b_id}`}
                className="flex flex-col gap-1.5 px-4 py-3 text-sm"
                data-testid="overlap-pair"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="inline-flex flex-wrap items-baseline gap-1.5 text-slate-700">
                    <PortfolioLink id={pair.a_id} label={pair.a_label} />
                    <span className="text-slate-400">&amp;</span>
                    <PortfolioLink id={pair.b_id} label={pair.b_label} />
                  </span>
                  <span className="font-semibold tabular-nums text-slate-900">
                    {formatPercent(pair.overlap, 0)}
                  </span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-slate-100" aria-hidden="true">
                  <div
                    className="h-1.5 rounded-full bg-emerald-500"
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <p className="text-xs text-slate-500">
                  {pair.shared_count === 0
                    ? 'No shared names'
                    : `${pair.shared_count} shared ${
                        pair.shared_count === 1 ? 'name' : 'names'
                      }: ${pair.shared_tickers.join(', ')}`}
                </p>
              </li>
            );
          })}
        </ul>
      </div>

      <div className={CARD_CLASS}>
        <div className="border-b border-slate-200 p-4">
          <h3 className="text-lg font-semibold text-slate-900">Most commonly held</h3>
          <p className="text-sm text-slate-500">Names held by two or more portfolios.</p>
        </div>
        {data.common_holdings.length === 0 ? (
          <p className="p-6 text-slate-500">No name is held by more than one portfolio.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[280px] border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                  <th className="px-4 py-3">Ticker</th>
                  <th className="px-4 py-3 text-right">Portfolios</th>
                  <th className="px-4 py-3 text-right">Combined value</th>
                </tr>
              </thead>
              <tbody>
                {data.common_holdings.map((holding) => (
                  <tr
                    key={holding.ticker}
                    className="border-b border-slate-100"
                    data-testid="common-holding"
                  >
                    <td className="px-4 py-3 font-medium text-slate-900">
                      {holding.ticker}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                      {holding.holder_count}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                      {formatCurrency(holding.combined_market_value)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
