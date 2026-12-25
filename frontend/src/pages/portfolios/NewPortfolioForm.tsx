import { useState } from 'react';
import { useEnvironment } from '../../api/system';
import { BuildAIPortfolioCard } from './BuildAIPortfolioCard';
import { BuildRulesPortfolioCard } from './BuildRulesPortfolioCard';
import { CONTROL_CARD_CLASS } from './buildFormControls';

type Manager = 'ai' | 'rules';

const MANAGERS: readonly {
  readonly value: Manager;
  readonly label: string;
  readonly hint: string;
}[] = [
  {
    value: 'ai',
    label: 'AI',
    hint: 'An AI model decides what to hold. You choose its signals, risk profile and schedule.',
  },
  {
    value: 'rules',
    label: 'Technical rules (experiment)',
    hint: 'Fixed rules rank all stocks by their past return once a month. No AI and no AI cost.',
  },
];

function ManagerChoice({
  value,
  onChange,
}: {
  value: Manager;
  onChange: (manager: Manager) => void;
}) {
  return (
    <fieldset className="mb-5 border-b border-slate-200 pb-5">
      <legend className="text-sm font-medium text-slate-700">Who manages the portfolio?</legend>
      <div className="mt-1 grid gap-2 sm:grid-cols-2">
        {MANAGERS.map((manager) => (
          <label key={manager.value} className={`${CONTROL_CARD_CLASS} cursor-pointer`}>
            <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
              <input
                type="radio"
                name="portfolio-manager"
                value={manager.value}
                checked={value === manager.value}
                onChange={() => onChange(manager.value)}
                aria-labelledby={`portfolio-manager-${manager.value}-label`}
                aria-describedby={`portfolio-manager-${manager.value}-hint`}
              />
              <span id={`portfolio-manager-${manager.value}-label`}>{manager.label}</span>
            </span>
            <span
              id={`portfolio-manager-${manager.value}-hint`}
              className="mt-1 block text-xs text-slate-500"
            >
              {manager.hint}
            </span>
          </label>
        ))}
      </div>
      <p className="mt-1 text-xs text-slate-500">This choice cannot be changed later.</p>
      {value === 'rules' && (
        <p
          role="note"
          className="mt-3 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          Technical rules are an experiment. They passed 4 of the 6 checks of their backtest, and
          their lead over the market could be chance.
        </p>
      )}
    </fieldset>
  );
}

/** The build form for a new portfolio, with a choice of its manager where rules are offered. */
export function NewPortfolioForm() {
  const { data: environment } = useEnvironment();
  const [manager, setManager] = useState<Manager>('ai');

  if (environment?.rules_portfolios_offered !== true) return <BuildAIPortfolioCard />;

  const managerChoice = <ManagerChoice value={manager} onChange={setManager} />;
  return manager === 'ai' ? (
    <BuildAIPortfolioCard managerChoice={managerChoice} />
  ) : (
    <BuildRulesPortfolioCard managerChoice={managerChoice} />
  );
}
