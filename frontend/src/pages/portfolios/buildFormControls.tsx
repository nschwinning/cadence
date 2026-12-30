// Controls that the build forms of AI and rules-based portfolios share.
import { useState } from 'react';
import { useBenchmarks } from '../../api/paperTrading';
import { useUniverses } from '../../api/universe';
import { SavingsPlanFields } from '../../components/SavingsPlanFields';
import {
  DEFAULT_CHURN_DRAFT,
  MAX_CHURN_DRIFT_BAND_POINTS,
  MAX_CHURN_MIN_HOLDING_DAYS,
  MAX_CHURN_MIN_TRADE_USD,
  churnDraftErrors,
  churnDraftToValues,
  type ChurnDraft,
  type ChurnDraftErrors,
} from '../../lib/churnControl';
import {
  EMPTY_SAVINGS_PLAN_DRAFT,
  draftToInput,
  type SavingsPlanDraft,
} from '../../lib/savingsPlan';
import { UNIVERSE_NAMES, WATCHLIST_INDEX_NAME } from '../../lib/universes';
import type { RulesPortfolioBuildRequest, UniverseKey } from '../../types/api';

/** Default benchmark id preselected in the build forms (S&P 500). */
const DEFAULT_BENCHMARK = 'SP500';

/** Shared classes for the plain `<select>` controls in the basics column. */
export const SELECT_CLASS =
  'mt-1 w-full rounded border border-slate-300 px-3 py-1.5 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500';

/** Shared classes for a single advanced / risk-control card. */
export const CONTROL_CARD_CLASS =
  'flex flex-col gap-1 rounded-lg border border-slate-200 p-3';

/**
 * A labelled number input with an inline unit adornment ($ prefix or % suffix)
 * and a hint line that doubles as its inline validation message (red when the
 * field is invalid). The unit stays in the visible label too so it is part of
 * the accessible name.
 */
export function NumberField({
  id,
  label,
  unit,
  unitSide = 'suffix',
  value,
  onChange,
  min,
  max,
  step,
  hint,
  invalid = false,
}: {
  id: string;
  label: string;
  unit?: string;
  unitSide?: 'prefix' | 'suffix';
  value: string;
  onChange: (value: string) => void;
  min?: number;
  max?: number;
  step?: number;
  hint?: string;
  invalid?: boolean;
}) {
  const hintId = hint ? `${id}-hint` : undefined;
  const borderClass = invalid
    ? 'border-red-400 focus:border-red-500 focus:ring-red-500'
    : 'border-slate-300 focus:border-emerald-500 focus:ring-emerald-500';
  const padClass =
    unit === undefined
      ? 'px-3'
      : unitSide === 'prefix'
        ? 'pl-7 pr-3'
        : 'pl-3 pr-8';
  return (
    <div>
      <label
        htmlFor={id}
        className="block text-sm font-medium text-slate-700"
      >
        {label}
      </label>
      <div className="relative mt-1">
        {unit !== undefined && unitSide === 'prefix' && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-sm text-slate-400"
          >
            {unit}
          </span>
        )}
        <input
          id={id}
          type="number"
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-invalid={invalid || undefined}
          aria-describedby={hintId}
          className={`w-full rounded border py-1.5 text-sm text-slate-900 focus:outline-none focus:ring-1 ${padClass} ${borderClass}`}
        />
        {unit !== undefined && unitSide === 'suffix' && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 flex items-center pr-3 text-sm text-slate-400"
          >
            {unit}
          </span>
        )}
      </div>
      {hint && (
        <p
          id={hintId}
          className={`mt-1 text-xs ${invalid ? 'text-red-700' : 'text-slate-500'}`}
        >
          {hint}
        </p>
      )}
    </div>
  );
}

interface ChurnSettings {
  readonly isEnabled: boolean;
  readonly setIsEnabled: (isEnabled: boolean) => void;
  readonly draft: ChurnDraft;
  readonly setDraft: (draft: ChurnDraft) => void;
  readonly errors: ChurnDraftErrors;
}

interface StopLossSettings {
  readonly isEnabled: boolean;
  readonly setIsEnabled: (isEnabled: boolean) => void;
  readonly percent: string;
  readonly setPercent: (percent: string) => void;
  readonly isValid: boolean;
}

interface SavingsPlanSettings {
  readonly isEnabled: boolean;
  readonly setIsEnabled: (isEnabled: boolean) => void;
  readonly draft: SavingsPlanDraft;
  readonly setDraft: (draft: SavingsPlanDraft) => void;
}

/** State of the shared controls and the part of the build request they describe. */
export interface SharedBuildSettings {
  readonly universe: UniverseKey;
  readonly setUniverse: (universe: UniverseKey) => void;
  readonly benchmark: string;
  readonly setBenchmark: (benchmark: string) => void;
  readonly churn: ChurnSettings;
  readonly stopLoss: StopLossSettings;
  readonly savingsPlan: SavingsPlanSettings;
  readonly isValid: boolean;
  readonly request: Omit<
    RulesPortfolioBuildRequest,
    'rule_version' | 'rebalance_cadence' | 'allocated_capital' | 'include_watchlist'
  >;
}

export function useSharedBuildSettings(
  initialChurn: ChurnDraft = DEFAULT_CHURN_DRAFT,
): SharedBuildSettings {
  const { data: universes } = useUniverses();
  const [universe, setUniverse] = useState<UniverseKey>('sp500');
  const [chosenBenchmark, setChosenBenchmark] = useState<string | null>(null);
  const [churnEnabled, setChurnEnabled] = useState(true);
  const [churnDraft, setChurnDraft] = useState(initialChurn);
  const [stopLossEnabled, setStopLossEnabled] = useState(false);
  const [stopLossPercent, setStopLossPercent] = useState('15');
  const [savingsPlanEnabled, setSavingsPlanEnabled] = useState(false);
  const [savingsPlanDraft, setSavingsPlanDraft] = useState(EMPTY_SAVINGS_PLAN_DRAFT);

  // The universe suggests its benchmark until the user chooses one.
  const benchmark =
    chosenBenchmark ??
    universes?.find((candidate) => candidate.key === universe)?.benchmark ??
    DEFAULT_BENCHMARK;
  const churnValues = churnEnabled ? churnDraftToValues(churnDraft) : null;
  const stopLossFraction = Number.parseFloat(stopLossPercent) / 100;
  const stopLossValid = !stopLossEnabled || (stopLossFraction > 0 && stopLossFraction < 1);
  const savingsPlanInput = savingsPlanEnabled ? draftToInput(savingsPlanDraft) : null;

  return {
    universe,
    setUniverse,
    benchmark,
    setBenchmark: setChosenBenchmark,
    churn: {
      isEnabled: churnEnabled,
      setIsEnabled: setChurnEnabled,
      draft: churnDraft,
      setDraft: setChurnDraft,
      errors: churnDraftErrors(churnDraft),
    },
    stopLoss: {
      isEnabled: stopLossEnabled,
      setIsEnabled: setStopLossEnabled,
      percent: stopLossPercent,
      setPercent: setStopLossPercent,
      isValid: stopLossValid,
    },
    savingsPlan: {
      isEnabled: savingsPlanEnabled,
      setIsEnabled: setSavingsPlanEnabled,
      draft: savingsPlanDraft,
      setDraft: setSavingsPlanDraft,
    },
    isValid:
      stopLossValid &&
      (!churnEnabled || churnValues !== null) &&
      (!savingsPlanEnabled || savingsPlanInput !== null),
    request: {
      universe,
      benchmark,
      churn_control_enabled: churnEnabled,
      ...(churnValues
        ? {
            churn_min_trade_usd: churnValues.min_trade_usd,
            churn_drift_band_pct: churnValues.drift_band_pct,
            churn_min_holding_days: churnValues.min_holding_days,
          }
        : {}),
      stop_loss_enabled: stopLossEnabled,
      stop_loss_pct: stopLossEnabled ? stopLossFraction : null,
      ...(savingsPlanInput ? { savings_plan: savingsPlanInput } : {}),
    },
  };
}

/** Which index the watchlist refers to, and what that means for a portfolio of `universe`. */
export function WatchlistIndexHint({ universe }: { readonly universe: UniverseKey }) {
  return (
    <>
      The watchlist refers to the {WATCHLIST_INDEX_NAME}: a watchlist stock that joins the{' '}
      {WATCHLIST_INDEX_NAME} moves from the watchlist to the {WATCHLIST_INDEX_NAME} universe.
      {universe !== 'sp500' &&
        ` This portfolio then sells it, because it uses the ${UNIVERSE_NAMES[universe]} universe.`}
    </>
  );
}

export function BenchmarkSelect({
  idPrefix,
  value,
  onChange,
}: {
  idPrefix: string;
  value: string;
  onChange: (benchmark: string) => void;
}) {
  const { data: benchmarks } = useBenchmarks();
  const benchmarkCatalog = Array.isArray(benchmarks) ? benchmarks : null;
  return (
    <div>
      <label
        htmlFor={`${idPrefix}-benchmark`}
        className="block text-sm font-medium text-slate-700"
      >
        Benchmark
      </label>
      <select
        id={`${idPrefix}-benchmark`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={SELECT_CLASS}
      >
        {(benchmarkCatalog ?? [{ id: DEFAULT_BENCHMARK, name: 'S&P 500' }]).map(
          (b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ),
        )}
      </select>
    </div>
  );
}

/** Churn control: hold back small, recent or within-band orders. */
export function ChurnControlCard({
  idPrefix,
  churn,
}: {
  idPrefix: string;
  churn: ChurnSettings;
}) {
  return (
    <div className={CONTROL_CARD_CLASS}>
      <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
        <input
          type="checkbox"
          checked={churn.isEnabled}
          onChange={(e) => churn.setIsEnabled(e.target.checked)}
          aria-expanded={churn.isEnabled}
          aria-controls={`${idPrefix}-churn-panel`}
          className="h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
        />
        Reduce churn
      </label>
      <p className="text-xs text-slate-500">
        Rebalances skip orders that are too small, that only nudge a
        position already close to its target, or that sell a position
        bought only days ago. Set a rule to 0 to turn it off. You can
        change this later on the portfolio page.
      </p>
      {churn.isEnabled && (
        <div
          id={`${idPrefix}-churn-panel`}
          className="mt-1 border-l-2 border-slate-100 pl-3"
        >
          <div className="grid grid-cols-1 gap-3">
            <NumberField
              id={`${idPrefix}-churn-min-trade`}
              label="Minimum trade ($)"
              unit="$"
              unitSide="prefix"
              min={0}
              max={MAX_CHURN_MIN_TRADE_USD}
              step={1}
              value={churn.draft.minTradeUsd}
              onChange={(v) => churn.setDraft({ ...churn.draft, minTradeUsd: v })}
              hint="Orders below this amount are skipped; full exits always go through."
              invalid={churn.errors.minTradeUsd}
            />
            <NumberField
              id={`${idPrefix}-churn-drift-band`}
              label="Drift band (points)"
              min={0}
              max={MAX_CHURN_DRIFT_BAND_POINTS}
              step={0.5}
              value={churn.draft.driftBandPoints}
              onChange={(v) => churn.setDraft({ ...churn.draft, driftBandPoints: v })}
              hint="A holding within this many percentage points of its target is left alone (0–50)."
              invalid={churn.errors.driftBandPoints}
            />
            <NumberField
              id={`${idPrefix}-churn-min-holding`}
              label="Minimum holding period (days)"
              min={0}
              max={MAX_CHURN_MIN_HOLDING_DAYS}
              step={1}
              value={churn.draft.minHoldingDays}
              onChange={(v) => churn.setDraft({ ...churn.draft, minHoldingDays: v })}
              hint="Positions are not sold within this many days of opening (whole days, 0–365)."
              invalid={churn.errors.minHoldingDays}
            />
          </div>
        </div>
      )}
    </div>
  );
}

export function StopLossCard({
  idPrefix,
  stopLoss,
  note,
}: {
  idPrefix: string;
  stopLoss: StopLossSettings;
  note?: string;
}) {
  return (
    <div className={CONTROL_CARD_CLASS}>
      <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
        <input
          type="checkbox"
          checked={stopLoss.isEnabled}
          onChange={(e) => stopLoss.setIsEnabled(e.target.checked)}
          aria-expanded={stopLoss.isEnabled}
          aria-controls={`${idPrefix}-stop-loss-panel`}
          className="h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
        />
        Enable hard stop-loss
      </label>
      <p className="text-xs text-slate-500">
        When enabled, each open position is sold in whole once its
        market price falls to or below its average cost minus this
        percentage.
      </p>
      {note && <p className="text-xs text-slate-500">{note}</p>}
      {stopLoss.isEnabled && (
        <div
          id={`${idPrefix}-stop-loss-panel`}
          className="mt-1 border-l-2 border-slate-100 pl-3"
        >
          <NumberField
            id={`${idPrefix}-stop-loss-pct`}
            label="Stop-loss threshold (%)"
            unit="%"
            min={1}
            max={99}
            step={1}
            value={stopLoss.percent}
            onChange={stopLoss.setPercent}
            hint="Between 1% and 99% below average cost."
            invalid={!stopLoss.isValid}
          />
        </div>
      )}
    </div>
  );
}

/** Recurring contribution. */
export function SavingsPlanControlCard({
  idPrefix,
  savingsPlan,
}: {
  idPrefix: string;
  savingsPlan: SavingsPlanSettings;
}) {
  return (
    <div className={CONTROL_CARD_CLASS}>
      <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
        <input
          type="checkbox"
          checked={savingsPlan.isEnabled}
          onChange={(e) => savingsPlan.setIsEnabled(e.target.checked)}
          aria-expanded={savingsPlan.isEnabled}
          aria-controls={`${idPrefix}-savings-plan-panel`}
          className="h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
        />
        Add a savings plan
      </label>
      <p className="text-xs text-slate-500">
        Adds a fixed amount weekly or monthly. Each payment is added as
        cash and invested at the portfolio&apos;s next scheduled
        rebalance. A payment is skipped when your account lacks free
        capital.
      </p>
      {savingsPlan.isEnabled && (
        <div
          id={`${idPrefix}-savings-plan-panel`}
          className="mt-1 border-l-2 border-slate-100 pl-3"
        >
          <SavingsPlanFields
            idPrefix={`${idPrefix}-savings-plan`}
            value={savingsPlan.draft}
            onChange={savingsPlan.setDraft}
          />
        </div>
      )}
    </div>
  );
}
