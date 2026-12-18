import type { SavingsPlanFrequency, SavingsPlanInput } from '../types/api';

/** Weekday names indexed like the API (Monday=0 … Sunday=6). */
export const WEEKDAYS = [
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
  'Sunday',
] as const;

/** Monthly plans pay on day 1–28 so every month has the day. */
export const MAX_DAY_OF_MONTH = 28;

export const MIN_PLAN_AMOUNT = 1;

/** Form state for a plan; numbers stay strings while the user types. */
export interface SavingsPlanDraft {
  amount: string;
  frequency: SavingsPlanFrequency;
  weekday: string;
  dayOfMonth: string;
}

export const EMPTY_SAVINGS_PLAN_DRAFT: SavingsPlanDraft = {
  amount: '',
  frequency: 'monthly',
  weekday: '',
  dayOfMonth: '',
};

/** "$50" for whole dollars, "$12.50" otherwise. */
export function formatPlanAmount(amount: number): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(amount);
}

/** The schedule in words, e.g. "$50 monthly on day 1" or "$25 weekly on Friday". */
export function describeSchedule(plan: SavingsPlanInput): string {
  const amount = formatPlanAmount(plan.amount);
  if (plan.frequency === 'weekly') {
    const day = plan.weekday == null ? '—' : (WEEKDAYS[plan.weekday] ?? '—');
    return `${amount} weekly on ${day}`;
  }
  return `${amount} monthly on day ${plan.day_of_month ?? '—'}`;
}

/** Whether the amount is at least $1 with at most two decimals (whole cents). */
export function isValidPlanAmount(value: string): boolean {
  if (value.trim() === '') return false;
  const amount = Number(value);
  return (
    Number.isFinite(amount) &&
    amount >= MIN_PLAN_AMOUNT &&
    Math.abs(amount * 100 - Math.round(amount * 100)) < 1e-6
  );
}

function parseDay(value: string, min: number, max: number): number | null {
  if (value === '') return null;
  const day = Number(value);
  return Number.isInteger(day) && day >= min && day <= max ? day : null;
}

/** The API payload for a valid draft, or `null` when the draft is invalid. */
export function draftToInput(draft: SavingsPlanDraft): SavingsPlanInput | null {
  if (!isValidPlanAmount(draft.amount)) return null;
  const amount = Number(draft.amount);
  if (draft.frequency === 'weekly') {
    const weekday = parseDay(draft.weekday, 0, WEEKDAYS.length - 1);
    return weekday === null ? null : { amount, frequency: 'weekly', weekday };
  }
  const day = parseDay(draft.dayOfMonth, 1, MAX_DAY_OF_MONTH);
  return day === null ? null : { amount, frequency: 'monthly', day_of_month: day };
}

/** A draft pre-filled from an existing plan (for editing). */
export function planToDraft(plan: SavingsPlanInput): SavingsPlanDraft {
  return {
    amount: String(plan.amount),
    frequency: plan.frequency,
    weekday: plan.weekday == null ? '' : String(plan.weekday),
    dayOfMonth: plan.day_of_month == null ? '' : String(plan.day_of_month),
  };
}
