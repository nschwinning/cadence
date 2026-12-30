import { useState } from 'react';
import type { FormEvent } from 'react';
import { useStartPortfolioBacktest } from '../../api/backtests';
import { describeRequestError } from '../../api/errors';
import { UniverseChoice } from '../../components/UniverseChoice';
import { formatCurrency, formatTooltipDate } from '../../lib/format';
import { UNIVERSE_NAMES } from '../../lib/universes';
import type { BacktestFeed, PortfolioBacktestOptions, UniverseKey } from '../../types/api';
import {
  DateInput,
  FeedSelect,
  MAX_CAPITAL,
  NumberInput,
  isValidCost,
  isValidPeriod,
  parseNumber,
} from './backtestFormFields';
import { PRIMARY_BUTTON_CLASS } from './backtestUi';
import { UNIVERSE_FUNDS } from './portfolioBacktestUi';

/** The server refuses a run with fewer eligible stocks. */
const MIN_STOCKS = 30;

function RulesDescription({ universe }: { universe: UniverseKey }) {
  return (
    <div className="rounded border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
      <h3 className="font-semibold text-slate-900">The rules</h3>
      <p className="mt-1">
        Decisions are made after the last close of each month, for all stocks of the{' '}
        {UNIVERSE_NAMES[universe]} universe that are eligible today. Orders fill at the next open.
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>
          <strong>Ranking:</strong> stocks are ordered by their return over the past year, without
          the latest month. The portfolio aims for 10% of the ranked stocks, at least 5.
        </li>
        <li>
          <strong>Buy:</strong> the best-ranked stocks in a long-term uptrend (close above the
          200-day average, 50-day average above it, 200-day average not falling) that also have a
          positive MACD histogram, an RSI above 50 and a higher close than 120 trading days ago.
        </li>
        <li>
          <strong>Sell:</strong> stocks that lose the long-term uptrend or whose rank is worse
          than twice the number of positions.
        </li>
        <li>
          <strong>Weights:</strong> every position has the same size. Places that no stock qualifies
          for stay in cash.
        </li>
      </ul>
      <h3 className="mt-3 font-semibold text-slate-900">Four fixed variants</h3>
      <ul className="mt-1 list-disc space-y-1 pl-5">
        <li>
          <strong>Main:</strong> the rules above.
        </li>
        <li>
          <strong>Broader:</strong> positions for 20% of the ranked stocks.
        </li>
        <li>
          <strong>Shorter look-back:</strong> ranks by the past 126 trading days instead of 252.
        </li>
        <li>
          <strong>Without indicators:</strong> only the ranking decides.
        </li>
      </ul>
      <p className="mt-3">
        For comparison, <em>main</em> and <em>without indicators</em> are also simulated with weekly
        and with daily decisions. The checks use the monthly ones.
      </p>
      <p className="mt-3">
        The variants are compared with {UNIVERSE_FUNDS[universe]} and with holding all stocks in
        equal weights. Only a run with the default settings counts for the decision about live portfolios.
      </p>
    </div>
  );
}

/** The form that queues a portfolio backtest, pre-filled with the server's defaults. */
export function StartPortfolioBacktestForm({
  options,
  onStarted,
}: {
  options: PortfolioBacktestOptions;
  onStarted: () => void;
}) {
  const start = useStartPortfolioBacktest();
  const [universe, setUniverse] = useState<UniverseKey>('sp500');
  const [feed, setFeed] = useState<BacktestFeed>(options.feed);
  const [firstDay, setFirstDay] = useState(options.earliest_starts[options.feed]);
  const [lastDay, setLastDay] = useState(options.end);
  const [capital, setCapital] = useState(String(options.initial_capital));
  const [fee, setFee] = useState(String(options.fee_bps));
  const [slippage, setSlippage] = useState(String(options.slippage_bps));

  const earliestStart = options.earliest_starts[feed];
  const capitalValue = parseNumber(capital);
  const capitalValid = capitalValue >= options.min_initial_capital && capitalValue <= MAX_CAPITAL;
  const feeValue = parseNumber(fee);
  const slippageValue = parseNumber(slippage);
  const periodValid = isValidPeriod(firstDay, lastDay);
  const canSubmit =
    capitalValid && isValidCost(feeValue) && isValidCost(slippageValue) && periodValid;

  const handleFeedChange = (chosen: BacktestFeed) => {
    setFeed(chosen);
    if (firstDay === earliestStart) setFirstDay(options.earliest_starts[chosen]);
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) return;
    start.mutate(
      {
        universe,
        start: firstDay,
        end: lastDay,
        initial_capital: capitalValue,
        fee_bps: feeValue,
        slippage_bps: slippageValue,
        feed,
      },
      { onSuccess: onStarted },
    );
  };

  return (
    <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-5" noValidate>
      <UniverseChoice
        name="backtest-universe"
        value={universe}
        onChange={setUniverse}
        minStocks={MIN_STOCKS}
      />
      <RulesDescription universe={universe} />

      <div className="grid gap-4 sm:grid-cols-3">
        <DateInput
          id="backtest-start"
          label="From"
          min={earliestStart}
          value={firstDay}
          invalid={!periodValid}
          onChange={setFirstDay}
        />
        <DateInput
          id="backtest-end"
          label="To"
          min={earliestStart}
          value={lastDay}
          invalid={!periodValid}
          onChange={setLastDay}
        />
        <FeedSelect id="backtest-feed" value={feed} onChange={handleFeedChange} />
        <NumberInput
          id="backtest-capital"
          label="Capital (USD)"
          hint={`At least ${formatCurrency(options.min_initial_capital)}.`}
          value={capital}
          invalid={!capitalValid}
          onChange={setCapital}
        />
        <NumberInput
          id="backtest-fee"
          label="Fee per order (bps)"
          hint="100 bps = 1% of the order value."
          value={fee}
          invalid={!isValidCost(feeValue)}
          onChange={setFee}
        />
        <NumberInput
          id="backtest-slippage"
          label="Slippage per order (bps)"
          hint="How much worse than the opening price orders fill."
          value={slippage}
          invalid={!isValidCost(slippageValue)}
          onChange={setSlippage}
        />
      </div>
      <p className="text-sm text-slate-500">
        The period must cover at least 12 months. Prices from {feed.toUpperCase()} allow a start from{' '}
        {formatTooltipDate(earliestStart)}, because the ranking needs a year of earlier prices.
      </p>

      {start.isError && (
        <p role="alert" className="text-sm text-red-700">
          {describeRequestError(start.error).message}
        </p>
      )}

      <div>
        <button
          type="submit"
          disabled={!canSubmit || start.isPending}
          className={PRIMARY_BUTTON_CLASS}
        >
          {start.isPending ? 'Starting…' : 'Start backtest'}
        </button>
      </div>
    </form>
  );
}
