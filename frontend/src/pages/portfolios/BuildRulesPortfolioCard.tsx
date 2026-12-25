import { useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { useBuildRulesPortfolio } from '../../api/aiPortfolio';
import { describeRequestError } from '../../api/errors';
import type { RuleVersion } from '../../types/api';
import { BuildOutcome } from './BuildOutcome';
import {
  BenchmarkSelect,
  CONTROL_CARD_CLASS,
  ChurnControlCard,
  NumberField,
  SavingsPlanControlCard,
  StopLossCard,
  useSharedBuildSettings,
} from './buildFormControls';

/** The smallest capital the server accepts, because it is split over many stocks. */
const MIN_CAPITAL = 5_000;

const RULE_VERSIONS: readonly {
  readonly value: RuleVersion;
  readonly label: string;
  readonly hint: string;
}[] = [
  {
    value: 'with_indicators',
    label: 'With indicators',
    hint: 'A stock also needs a confirmed uptrend. Fell less in the backtest, but earned less.',
  },
  {
    value: 'without_indicators',
    label: 'Without indicators',
    hint: 'Only the ranking decides. Earned more in the backtest, but fell further.',
  },
];

const BUY_RULES = {
  with_indicators:
    'the best-ranked stocks in a long-term uptrend (close above the 200-day average, 50-day average above it, 200-day average not falling) that also have a positive MACD histogram, an RSI above 50 and a higher close than 120 trading days ago.',
  without_indicators: 'the best-ranked stocks, until every place is filled.',
} as const satisfies Record<RuleVersion, string>;

const SELL_RULES = {
  with_indicators:
    'stocks that lose the long-term uptrend, whose rank is worse than twice the number of places, or that are no longer eligible.',
  without_indicators:
    'stocks whose rank is worse than twice the number of places, or that are no longer eligible.',
} as const satisfies Record<RuleVersion, string>;

const CASH_RULES = {
  with_indicators: 'Places that no stock qualifies for stay in cash, plus a small reserve.',
  without_indicators:
    'Only a small reserve stays in cash, unless there are too few stocks to fill every place.',
} as const satisfies Record<RuleVersion, string>;

function RulesDescription({ ruleVersion }: { ruleVersion: RuleVersion }) {
  return (
    <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
      <p>
        The portfolio holds stocks only and trades once a month, at the first rebalance of the
        month. It decides with the closing prices of the trading day before.
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>
          <strong>Ranking:</strong> all eligible stocks are ordered by their return over the past
          year, without the latest month. There are places for 10% of the ranked stocks, at least 5.
        </li>
        <li>
          <strong>Buy:</strong> {BUY_RULES[ruleVersion]}
        </li>
        <li>
          <strong>Keep:</strong> stocks it already holds, until a reason to sell applies. A stock
          with missing prices is kept.
        </li>
        <li>
          <strong>Sell:</strong> {SELL_RULES[ruleVersion]} Better-ranked stocks replace a holding
          when there are more holdings than places.
        </li>
        <li>
          <strong>Weights and cash:</strong> every place has the same size. {CASH_RULES[ruleVersion]}
        </li>
      </ul>
    </div>
  );
}

function RuleVersionChoice({
  value,
  onChange,
}: {
  value: RuleVersion;
  onChange: (ruleVersion: RuleVersion) => void;
}) {
  return (
    <fieldset>
      <legend className="text-sm font-medium text-slate-700">Rule version</legend>
      <div className="mt-1 grid gap-2 sm:grid-cols-2">
        {RULE_VERSIONS.map((version) => (
          <label key={version.value} className={`${CONTROL_CARD_CLASS} cursor-pointer`}>
            <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
              <input
                type="radio"
                name="rule-version"
                value={version.value}
                checked={value === version.value}
                onChange={() => onChange(version.value)}
                aria-labelledby={`rule-version-${version.value}-label`}
                aria-describedby={`rule-version-${version.value}-hint`}
              />
              <span id={`rule-version-${version.value}-label`}>{version.label}</span>
            </span>
            <span
              id={`rule-version-${version.value}-hint`}
              className="mt-1 block text-xs text-slate-500"
            >
              {version.hint}
            </span>
          </label>
        ))}
      </div>
      <p className="mt-1 text-xs text-slate-500">The rule version cannot be changed later.</p>
    </fieldset>
  );
}

export function BuildRulesPortfolioCard({
  managerChoice,
}: {
  /** The choice between AI and rules, shown until the build has started. */
  managerChoice: ReactNode;
}) {
  const build = useBuildRulesPortfolio();
  const [ruleVersion, setRuleVersion] = useState<RuleVersion>('with_indicators');
  const [capital, setCapital] = useState('10000');
  const shared = useSharedBuildSettings();
  const [eventId, setEventId] = useState<string | null>(null);

  const capitalValue = Number.parseFloat(capital);
  const capitalValid = capitalValue >= MIN_CAPITAL;
  const canSubmit = capitalValid && shared.isValid;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) return;
    build.mutate(
      { rule_version: ruleVersion, allocated_capital: capitalValue, ...shared.request },
      { onSuccess: (response) => setEventId(response.event_id) },
    );
  };

  const reset = () => {
    setEventId(null);
    build.reset();
  };

  return (
    <div className="flex flex-col rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      {eventId === null && managerChoice}
      <h2 className="text-base font-semibold text-slate-900">Build a rules-based portfolio</h2>
      <p className="mt-1 text-xs text-slate-500">
        Opens a paper-trading session that starts with cash only and buys its first stocks at the
        next scheduled rebalance.
      </p>

      {eventId === null ? (
        <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-4" noValidate>
          <RuleVersionChoice value={ruleVersion} onChange={setRuleVersion} />
          <RulesDescription ruleVersion={ruleVersion} />

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <NumberField
              id="rules-capital"
              label="Capital ($)"
              unit="$"
              unitSide="prefix"
              min={MIN_CAPITAL}
              step={1000}
              value={capital}
              onChange={setCapital}
              hint="Minimum $5,000."
              invalid={!capitalValid}
            />
            <BenchmarkSelect
              idPrefix="rules"
              value={shared.benchmark}
              onChange={shared.setBenchmark}
            />
          </div>
          <div className="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">
            <ChurnControlCard idPrefix="rules" churn={shared.churn} />
            <StopLossCard
              idPrefix="rules"
              stopLoss={shared.stopLoss}
              note="The stop-loss was not part of the backtest of these rules."
            />
            <SavingsPlanControlCard idPrefix="rules" savingsPlan={shared.savingsPlan} />
          </div>

          {build.isError && (
            <p
              role="alert"
              className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800"
            >
              {describeRequestError(build.error).message}
            </p>
          )}

          <div className="flex flex-wrap items-center justify-end gap-3">
            {!canSubmit && (
              <p className="text-xs text-red-700">Fix the highlighted fields before building.</p>
            )}
            <button
              type="submit"
              disabled={!canSubmit || build.isPending}
              aria-busy={build.isPending}
              className="rounded bg-emerald-500 px-4 py-2 font-medium text-white hover:bg-emerald-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {build.isPending ? 'Starting…' : 'Build portfolio'}
            </button>
          </div>
        </form>
      ) : (
        <BuildOutcome eventId={eventId} onReset={reset} />
      )}
    </div>
  );
}
