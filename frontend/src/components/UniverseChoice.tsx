import { useUniverses } from '../api/universe';
import { findStockUniverse, UNIVERSE_KEYS, UNIVERSE_NAMES } from '../lib/universes';
import type { UniverseKey } from '../types/api';

const COMPANIES = {
  sp500: 'The largest US companies.',
  sp_midcap_400: 'Medium-sized US companies, smaller than those in the S&P 500.',
  sp_smallcap_600: 'Small US companies, smaller than those in the S&P MidCap 400.',
} as const satisfies Record<UniverseKey, string>;

function stockCountText(eligibleStocks: number, minStocks: number): string {
  if (eligibleStocks === 0) return 'Has no stocks yet.';
  const count = `${eligibleStocks} eligible stock${eligibleStocks === 1 ? '' : 's'}.`;
  return eligibleStocks < minStocks ? `${count} At least ${minStocks} are needed.` : count;
}

/** The choice of one stock universe; one with fewer than `minStocks` eligible stocks is disabled. */
export function UniverseChoice({
  name,
  value,
  onChange,
  minStocks = 1,
  note,
}: {
  readonly name: string;
  readonly value: UniverseKey;
  readonly onChange: (universe: UniverseKey) => void;
  readonly minStocks?: number;
  readonly note?: string;
}) {
  const { data: universes } = useUniverses();
  return (
    <fieldset>
      <legend className="text-sm font-medium text-slate-700">Universe</legend>
      <div className="mt-1 grid grid-cols-[repeat(auto-fit,minmax(11rem,1fr))] gap-2">
        {UNIVERSE_KEYS.map((key) => {
          const universe = findStockUniverse(universes, key);
          const isDisabled = universe !== undefined && universe.eligible_stocks < minStocks;
          return (
            <label
              key={key}
              className={`flex flex-col gap-1 rounded-lg border border-slate-200 p-3 ${
                isDisabled ? 'cursor-not-allowed bg-slate-50' : 'cursor-pointer'
              }`}
            >
              <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
                <input
                  type="radio"
                  name={name}
                  value={key}
                  checked={value === key}
                  disabled={isDisabled}
                  onChange={() => onChange(key)}
                  aria-labelledby={`${name}-${key}-label`}
                  aria-describedby={`${name}-${key}-hint`}
                />
                <span id={`${name}-${key}-label`}>{UNIVERSE_NAMES[key]}</span>
              </span>
              <span id={`${name}-${key}-hint`} className="mt-1 block text-xs text-slate-500">
                {COMPANIES[key]}
                {universe && ` ${stockCountText(universe.eligible_stocks, minStocks)}`}
              </span>
            </label>
          );
        })}
      </div>
      {note !== undefined && <p className="mt-1 text-xs text-slate-500">{note}</p>}
    </fieldset>
  );
}
