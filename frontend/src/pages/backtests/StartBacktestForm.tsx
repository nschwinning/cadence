import { useState } from 'react';
import type { FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { listAssets } from '../../api/assets';
import { useBacktestOptions, useStartBacktest } from '../../api/backtests';
import { usePresets } from '../../api/bots';
import { describeRequestError } from '../../api/errors';
import { AssetPicker } from '../../components/AssetPicker';
import { QueryErrorState } from '../../components/QueryErrorState';
import type {
  BacktestBarSize,
  BacktestFeed,
  BacktestListItem,
  BacktestOptions,
  BotPreset,
} from '../../types/api';
import { StartPortfolioBacktestForm } from './StartPortfolioBacktestForm';
import {
  DateInput,
  FeedSelect,
  MAX_CAPITAL,
  NumberInput,
  isValidCost,
  isValidPeriod,
  parseNumber,
} from './backtestFormFields';
import { BAR_SIZES, BAR_SIZE_LABELS, PRIMARY_BUTTON_CLASS } from './backtestUi';

const CHECKBOX_CLASS =
  'h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500';

const TRADING_DAYS_PER_CALENDAR_DAY = 252 / 365;
const MS_PER_DAY = 86_400_000;

function toggled<Value>(values: readonly Value[], value: Value): readonly Value[] {
  return values.includes(value) ? values.filter((entry) => entry !== value) : [...values, value];
}

/** Roughly how much work the server will count for these settings. */
function estimateEvaluations({
  options,
  presets,
  barSizes,
  stocks,
  start,
  end,
}: {
  options: BacktestOptions;
  presets: number;
  barSizes: readonly BacktestBarSize[];
  stocks: number;
  start: string;
  end: string;
}): number {
  const calendarDays = (Date.parse(end) - Date.parse(start)) / MS_PER_DAY + 1;
  const barsPerDay = barSizes.reduce((sum, size) => sum + options.bars_per_day[size], 0);
  return presets * stocks * barsPerDay * calendarDays * TRADING_DAYS_PER_CALENDAR_DAY;
}

function BotFields({
  options,
  presets,
  onStarted,
}: {
  options: BacktestOptions;
  presets: readonly BotPreset[];
  onStarted: () => void;
}) {
  const start = useStartBacktest();
  const [presetKeys, setPresetKeys] = useState<readonly string[]>([]);
  const [barSizes, setBarSizes] = useState<readonly BacktestBarSize[]>(BAR_SIZES);
  const [wholeUniverse, setWholeUniverse] = useState(true);
  const [tickers, setTickers] = useState<string[]>([]);
  const [firstDay, setFirstDay] = useState(options.start);
  const [lastDay, setLastDay] = useState(options.end);
  const [capital, setCapital] = useState(String(options.initial_capital));
  const [testPercent, setTestPercent] = useState(String(Math.round(options.test_share * 100)));
  const [fee, setFee] = useState(String(options.fee_bps));
  const [slippage, setSlippage] = useState(String(options.slippage_bps));
  const [feed, setFeed] = useState<BacktestFeed>(options.feed);

  const { data: universe } = useQuery({
    queryKey: ['backtest-universe-size'],
    queryFn: () =>
      listAssets({
        limit: 20,
        offset: 0,
        search: '',
        sort: 'ticker',
        direction: 'asc',
        categories: ['stock'],
        sectors: [],
        membership: 'universe',
      }),
  });

  const capitalValue = parseNumber(capital);
  const capitalValid = capitalValue > 0 && capitalValue <= MAX_CAPITAL;
  const testShare = parseNumber(testPercent) / 100;
  const testShareValid = testShare > 0 && testShare < 1;
  const feeValue = parseNumber(fee);
  const feeValid = isValidCost(feeValue);
  const slippageValue = parseNumber(slippage);
  const slippageValid = isValidCost(slippageValue);
  const periodValid = isValidPeriod(firstDay, lastDay);

  const canSubmit =
    presetKeys.length > 0 &&
    barSizes.length > 0 &&
    (wholeUniverse || tickers.length > 0) &&
    capitalValid &&
    testShareValid &&
    feeValid &&
    slippageValid &&
    periodValid;

  const stockCount = wholeUniverse ? universe?.total : tickers.length;
  const estimate =
    stockCount === undefined || !periodValid
      ? undefined
      : estimateEvaluations({
          options,
          presets: presetKeys.length,
          barSizes,
          stocks: stockCount,
          start: firstDay,
          end: lastDay,
        });
  const aboveLimit = estimate !== undefined && estimate > options.max_bar_evaluations;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) return;
    start.mutate(
      {
        preset_keys: presetKeys,
        bar_sizes: barSizes,
        tickers: wholeUniverse ? null : tickers,
        start: firstDay,
        end: lastDay,
        initial_capital: capitalValue,
        test_share: testShare,
        fee_bps: feeValue,
        slippage_bps: slippageValue,
        feed,
      },
      { onSuccess: onStarted },
    );
  };

  const allSelected = presetKeys.length === presets.length;

  return (
    <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-5" noValidate>
      <div role="group" aria-labelledby="backtest-presets">
        <div className="flex items-center gap-3">
          <span id="backtest-presets" className="text-sm font-medium text-slate-700">
            Presets ({presetKeys.length} of {presets.length})
          </span>
          <button
            type="button"
            onClick={() => setPresetKeys(allSelected ? [] : presets.map((preset) => preset.key))}
            className="text-sm font-medium text-emerald-700 hover:underline"
          >
            {allSelected ? 'Clear all' : 'Select all'}
          </button>
        </div>
        <div className="mt-1 grid max-h-52 gap-x-4 gap-y-1 overflow-y-auto rounded border border-slate-200 p-3 sm:grid-cols-2">
          {presets.map((preset) => (
            <label
              key={preset.key}
              title={preset.description}
              className="flex items-center gap-2 text-sm text-slate-800"
            >
              <input
                type="checkbox"
                checked={presetKeys.includes(preset.key)}
                onChange={() => setPresetKeys(toggled(presetKeys, preset.key))}
                className={CHECKBOX_CLASS}
              />
              {preset.display_name}
            </label>
          ))}
        </div>
      </div>

      <fieldset>
        <legend className="text-sm font-medium text-slate-700">Bar sizes</legend>
        <div className="mt-1 flex flex-wrap gap-4">
          {BAR_SIZES.map((size) => (
            <label key={size} className="flex items-center gap-2 text-sm text-slate-800">
              <input
                type="checkbox"
                checked={barSizes.includes(size)}
                onChange={() =>
                  setBarSizes(BAR_SIZES.filter((entry) => toggled(barSizes, size).includes(entry)))
                }
                className={CHECKBOX_CLASS}
              />
              {BAR_SIZE_LABELS[size]}
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset>
        <legend className="mb-1 text-sm font-medium text-slate-700">Stocks</legend>
        <AssetPicker
          selected={tickers}
          onChange={setTickers}
          wholeUniverse={wholeUniverse}
          onWholeUniverseChange={setWholeUniverse}
          wholeUniverseLabel="Test all eligible stocks"
          wholeUniverseNote="Uses every stock that is eligible today. Stocks that were removed or delisted earlier are missing, which makes results look better than they were."
        />
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-3">
        <DateInput
          id="backtest-start"
          label="From"
          min={options.earliest_start}
          value={firstDay}
          invalid={!periodValid}
          onChange={setFirstDay}
        />
        <DateInput
          id="backtest-end"
          label="To"
          min={options.earliest_start}
          value={lastDay}
          invalid={!periodValid}
          onChange={setLastDay}
        />
        <NumberInput
          id="backtest-test-share"
          label="Test period (%)"
          hint="Last part of the period, not used for ranking."
          value={testPercent}
          invalid={!testShareValid}
          onChange={setTestPercent}
        />
        <NumberInput
          id="backtest-capital"
          label="Capital (USD)"
          hint="Each period starts with this amount."
          value={capital}
          invalid={!capitalValid}
          onChange={setCapital}
        />
        <NumberInput
          id="backtest-fee"
          label="Fee per order (bps)"
          hint="100 bps = 1% of the order value."
          value={fee}
          invalid={!feeValid}
          onChange={setFee}
        />
        <NumberInput
          id="backtest-slippage"
          label="Slippage per order (bps)"
          hint="How much worse than the bar price orders fill."
          value={slippage}
          invalid={!slippageValid}
          onChange={setSlippage}
        />
        <FeedSelect id="backtest-feed" value={feed} onChange={setFeed} />
      </div>

      {estimate !== undefined && estimate > 0 && (
        <p className={`text-sm ${aboveLimit ? 'text-amber-800' : 'text-slate-500'}`}>
          About {(estimate / 1_000_000).toFixed(1)} million bar evaluations (limit{' '}
          {(options.max_bar_evaluations / 1_000_000).toFixed(0)} million).
          {aboveLimit &&
            ' This will probably be rejected: choose fewer presets, stocks or bar sizes, or a shorter period.'}
        </p>
      )}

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

const KINDS: readonly {
  readonly value: BacktestListItem['kind'];
  readonly label: string;
  readonly description: string;
}[] = [
  {
    value: 'bots',
    label: 'Bot backtest',
    description: 'Runs bot presets on single stocks and ranks them.',
  },
  {
    value: 'portfolio',
    label: 'Portfolio backtest',
    description: 'Runs one fixed rule system on all eligible stocks.',
  },
];

/** The form that queues a bot or a portfolio backtest, pre-filled with the server's defaults. */
export function StartBacktestForm({ onStarted }: { onStarted: () => void }) {
  const [kind, setKind] = useState<BacktestListItem['kind']>('bots');
  const options = useBacktestOptions();
  const presets = usePresets();
  const needed = kind === 'bots' ? [options, presets] : [options];
  const failed = needed.find((query) => query.isError);
  const isLoading = !failed && needed.some((query) => query.isPending);

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-lg font-semibold text-slate-900">New backtest</h2>
      <fieldset className="mt-4">
        <legend className="text-sm font-medium text-slate-700">Type</legend>
        <div className="mt-1 grid gap-3 sm:grid-cols-2">
          {KINDS.map((entry) => (
            <label
              key={entry.value}
              className="flex items-start gap-2 rounded border border-slate-200 p-3 text-sm has-[:checked]:border-emerald-500 has-[:checked]:bg-emerald-50"
            >
              <input
                type="radio"
                name="backtest-kind"
                value={entry.value}
                checked={kind === entry.value}
                onChange={() => setKind(entry.value)}
                aria-describedby={`backtest-kind-${entry.value}`}
                aria-label={entry.label}
                className="mt-0.5 h-4 w-4 border-slate-300 text-emerald-600 focus:ring-emerald-500"
              />
              <span>
                <span className="font-medium text-slate-900">{entry.label}</span>
                <span id={`backtest-kind-${entry.value}`} className="block text-slate-500">
                  {entry.description}
                </span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {failed && (
        <QueryErrorState
          className="mt-4"
          title="The form could not be loaded"
          error={failed.error}
          onRetry={() => void failed.refetch()}
          retrying={failed.isFetching}
        />
      )}
      {!failed && kind === 'bots' && options.data && presets.data && (
        <BotFields options={options.data} presets={presets.data} onStarted={onStarted} />
      )}
      {!failed && kind === 'portfolio' && options.data && (
        <StartPortfolioBacktestForm options={options.data.portfolio} onStarted={onStarted} />
      )}
      {isLoading && (
        <p role="status" className="mt-4 text-sm text-slate-500">
          Loading…
        </p>
      )}
    </div>
  );
}
