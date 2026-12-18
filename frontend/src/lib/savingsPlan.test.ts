import { describe, it, expect } from 'vitest';
import {
  describeSchedule,
  draftToInput,
  isValidPlanAmount,
  planToDraft,
} from './savingsPlan';

describe('describeSchedule', () => {
  it('describes a monthly plan', () => {
    expect(describeSchedule({ amount: 50, frequency: 'monthly', day_of_month: 1 })).toBe(
      '$50 monthly on day 1',
    );
  });

  it('describes a weekly plan by weekday name', () => {
    expect(describeSchedule({ amount: 25, frequency: 'weekly', weekday: 4 })).toBe(
      '$25 weekly on Friday',
    );
  });

  it('keeps cents when the amount has them', () => {
    expect(describeSchedule({ amount: 12.5, frequency: 'weekly', weekday: 0 })).toBe(
      '$12.50 weekly on Monday',
    );
  });
});

describe('isValidPlanAmount', () => {
  it.each(['1', '50', '12.34', '1000'])('accepts %s', (value) => {
    expect(isValidPlanAmount(value)).toBe(true);
  });

  it.each(['', '0', '0.99', '-5', '50.001', 'abc'])('rejects %s', (value) => {
    expect(isValidPlanAmount(value)).toBe(false);
  });
});

describe('draftToInput', () => {
  it('builds a monthly payload without a weekday', () => {
    expect(
      draftToInput({ amount: '50', frequency: 'monthly', weekday: '3', dayOfMonth: '1' }),
    ).toEqual({ amount: 50, frequency: 'monthly', day_of_month: 1 });
  });

  it('builds a weekly payload without a day of month', () => {
    expect(
      draftToInput({ amount: '25', frequency: 'weekly', weekday: '4', dayOfMonth: '15' }),
    ).toEqual({ amount: 25, frequency: 'weekly', weekday: 4 });
  });

  it('is invalid without the matching day', () => {
    expect(
      draftToInput({ amount: '25', frequency: 'weekly', weekday: '', dayOfMonth: '15' }),
    ).toBeNull();
    expect(
      draftToInput({ amount: '25', frequency: 'monthly', weekday: '4', dayOfMonth: '' }),
    ).toBeNull();
  });

  it('is invalid with an amount below $1', () => {
    expect(
      draftToInput({ amount: '0', frequency: 'monthly', weekday: '', dayOfMonth: '1' }),
    ).toBeNull();
  });

  it('is invalid with a day after the 28th', () => {
    expect(
      draftToInput({ amount: '50', frequency: 'monthly', weekday: '', dayOfMonth: '29' }),
    ).toBeNull();
  });

  it('round-trips an existing plan', () => {
    const plan = { amount: 25, frequency: 'weekly' as const, weekday: 4, day_of_month: null };
    expect(draftToInput(planToDraft(plan))).toEqual({
      amount: 25,
      frequency: 'weekly',
      weekday: 4,
    });
  });
});
