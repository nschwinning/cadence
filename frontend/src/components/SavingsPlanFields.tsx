import type { SavingsPlanFrequency } from '../types/api';
import {
  MAX_DAY_OF_MONTH,
  WEEKDAYS,
  isValidPlanAmount,
  type SavingsPlanDraft,
} from '../lib/savingsPlan';

const FIELD_CLASS =
  'mt-1 w-full rounded border px-3 py-1.5 text-sm text-slate-900 focus:outline-none focus:ring-1 disabled:opacity-60';
const VALID_BORDER = 'border-slate-300 focus:border-emerald-500 focus:ring-emerald-500';
const INVALID_BORDER = 'border-red-400 focus:border-red-500 focus:ring-red-500';

const FREQUENCIES: { value: SavingsPlanFrequency; label: string }[] = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
];

const DAYS_OF_MONTH = Array.from({ length: MAX_DAY_OF_MONTH }, (_, i) => i + 1);

/**
 * Amount, frequency and the matching day picker of a savings plan. Controlled:
 * the parent owns the draft and derives validity with `draftToInput`.
 */
export function SavingsPlanFields({
  idPrefix,
  value,
  onChange,
  disabled = false,
}: {
  idPrefix: string;
  value: SavingsPlanDraft;
  onChange: (next: SavingsPlanDraft) => void;
  disabled?: boolean;
}) {
  const amountInvalid = value.amount !== '' && !isValidPlanAmount(value.amount);
  const weekly = value.frequency === 'weekly';
  const dayValue = weekly ? value.weekday : value.dayOfMonth;
  const dayMissing = dayValue === '';

  return (
    <div className="grid grid-cols-1 gap-3">
      <div>
        <label
          htmlFor={`${idPrefix}-amount`}
          className="block text-sm font-medium text-slate-700"
        >
          Amount ($)
        </label>
        <input
          id={`${idPrefix}-amount`}
          type="number"
          min={1}
          step={0.01}
          inputMode="decimal"
          value={value.amount}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, amount: e.target.value })}
          aria-invalid={amountInvalid || undefined}
          aria-describedby={`${idPrefix}-amount-hint`}
          className={`${FIELD_CLASS} ${amountInvalid ? INVALID_BORDER : VALID_BORDER}`}
        />
        <p
          id={`${idPrefix}-amount-hint`}
          className={`mt-1 text-xs ${amountInvalid ? 'text-red-700' : 'text-slate-500'}`}
        >
          At least $1.00, in whole cents.
        </p>
      </div>

      <fieldset>
        <legend className="block text-sm font-medium text-slate-700">Frequency</legend>
        <div className="mt-1 flex gap-4">
          {FREQUENCIES.map((f) => (
            <label key={f.value} className="flex items-center gap-2 text-sm text-slate-800">
              <input
                type="radio"
                name={`${idPrefix}-frequency`}
                value={f.value}
                checked={value.frequency === f.value}
                disabled={disabled}
                onChange={() => onChange({ ...value, frequency: f.value })}
                className="h-4 w-4 border-slate-300 text-emerald-600 focus:ring-emerald-500"
              />
              {f.label}
            </label>
          ))}
        </div>
      </fieldset>

      <div>
        <label
          htmlFor={`${idPrefix}-day`}
          className="block text-sm font-medium text-slate-700"
        >
          {weekly ? 'Weekday' : 'Day of month'}
        </label>
        <select
          id={`${idPrefix}-day`}
          value={dayValue}
          disabled={disabled}
          onChange={(e) =>
            onChange(
              weekly
                ? { ...value, weekday: e.target.value }
                : { ...value, dayOfMonth: e.target.value },
            )
          }
          aria-invalid={dayMissing || undefined}
          className={`${FIELD_CLASS} bg-white ${VALID_BORDER}`}
        >
          <option value="">Choose…</option>
          {weekly
            ? WEEKDAYS.map((name, index) => (
                <option key={name} value={String(index)}>
                  {name}
                </option>
              ))
            : DAYS_OF_MONTH.map((day) => (
                <option key={day} value={String(day)}>
                  {day}
                </option>
              ))}
        </select>
        {!weekly && (
          <p className="mt-1 text-xs text-slate-500">
            Days 1–28, so the payment falls in every month.
          </p>
        )}
      </div>
    </div>
  );
}
