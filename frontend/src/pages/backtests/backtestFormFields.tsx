// Form parts shared by the start forms of bot and portfolio backtests.
import type { BacktestFeed } from '../../types/api';

const FIELD_CLASS =
  'mt-1 w-full rounded border px-3 py-1.5 text-sm text-slate-900 focus:outline-none focus:ring-1';
const OK_BORDER = 'border-slate-300 focus:border-emerald-500 focus:ring-emerald-500';
const BAD_BORDER = 'border-red-400 focus:border-red-500 focus:ring-red-500';

const FEEDS: readonly { readonly value: BacktestFeed; readonly label: string }[] = [
  { value: 'iex', label: 'IEX (one exchange, free)' },
  { value: 'sip', label: 'SIP (all exchanges)' },
];

export const MAX_CAPITAL = 1_000_000_000;
const MAX_COST_BPS = 1_000;

/** The number in a text field; NaN for an empty one, which `Number` would read as 0. */
export function parseNumber(text: string): number {
  return text.trim() === '' ? Number.NaN : Number(text);
}

/** Whether the server accepts this fee or slippage. */
export function isValidCost(basisPoints: number): boolean {
  return basisPoints >= 0 && basisPoints <= MAX_COST_BPS;
}

export function isValidPeriod(firstDay: string, lastDay: string): boolean {
  return firstDay !== '' && lastDay !== '' && firstDay <= lastDay;
}

export function NumberInput({
  id,
  label,
  hint,
  value,
  invalid,
  onChange,
}: {
  id: string;
  label: string;
  hint: string;
  value: string;
  invalid: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        {label}
      </label>
      <input
        id={id}
        type="number"
        step="any"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-invalid={invalid || undefined}
        aria-describedby={`${id}-hint`}
        className={`${FIELD_CLASS} ${invalid ? BAD_BORDER : OK_BORDER}`}
      />
      <p
        id={`${id}-hint`}
        className={`mt-1 text-xs ${invalid ? 'text-red-700' : 'text-slate-500'}`}
      >
        {hint}
      </p>
    </div>
  );
}

export function DateInput({
  id,
  label,
  min,
  value,
  invalid,
  onChange,
}: {
  id: string;
  label: string;
  min: string;
  value: string;
  invalid: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        {label}
      </label>
      <input
        id={id}
        type="date"
        min={min}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`${FIELD_CLASS} ${invalid ? BAD_BORDER : OK_BORDER}`}
      />
    </div>
  );
}

export function FeedSelect({
  id,
  value,
  onChange,
}: {
  id: string;
  value: BacktestFeed;
  onChange: (value: BacktestFeed) => void;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        Price source
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => {
          const chosen = FEEDS.find((entry) => entry.value === event.target.value);
          if (chosen) onChange(chosen.value);
        }}
        className={`${FIELD_CLASS} ${OK_BORDER}`}
      >
        {FEEDS.map((entry) => (
          <option key={entry.value} value={entry.value}>
            {entry.label}
          </option>
        ))}
      </select>
    </div>
  );
}
