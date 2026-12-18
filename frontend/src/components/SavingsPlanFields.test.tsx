import { describe, it, expect } from 'vitest';
import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SavingsPlanFields } from './SavingsPlanFields';
import {
  EMPTY_SAVINGS_PLAN_DRAFT,
  draftToInput,
  type SavingsPlanDraft,
} from '../lib/savingsPlan';

function Harness() {
  const [draft, setDraft] = useState<SavingsPlanDraft>(EMPTY_SAVINGS_PLAN_DRAFT);
  const input = draftToInput(draft);
  return (
    <>
      <SavingsPlanFields idPrefix="plan" value={draft} onChange={setDraft} />
      <output data-testid="payload">{input ? JSON.stringify(input) : 'invalid'}</output>
    </>
  );
}

describe('SavingsPlanFields', () => {
  it('starts monthly with the day-of-month picker offering days 1–28', () => {
    render(<Harness />);
    expect(screen.getByRole('radio', { name: 'Monthly' })).toBeChecked();
    const picker = screen.getByRole('combobox', { name: 'Day of month' });
    expect(picker.querySelectorAll('option')).toHaveLength(29);
    expect(screen.getByRole('option', { name: '28' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: '29' })).not.toBeInTheDocument();
  });

  it('switches to the weekday picker for weekly plans', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole('radio', { name: 'Weekly' }));

    expect(screen.queryByRole('combobox', { name: 'Day of month' })).not.toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Weekday' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Friday' })).toBeInTheDocument();
  });

  it('is valid only with an amount of at least $1 and a chosen day', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const payload = screen.getByTestId('payload');

    await user.type(screen.getByLabelText('Amount ($)'), '0');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Day of month' }), '1');
    expect(payload).toHaveTextContent('invalid');
    expect(screen.getByLabelText('Amount ($)')).toHaveAttribute('aria-invalid', 'true');

    await user.clear(screen.getByLabelText('Amount ($)'));
    await user.type(screen.getByLabelText('Amount ($)'), '50');
    expect(payload).toHaveTextContent('{"amount":50,"frequency":"monthly","day_of_month":1}');

    await user.click(screen.getByRole('radio', { name: 'Weekly' }));
    expect(payload).toHaveTextContent('invalid');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Weekday' }), 'Friday');
    expect(payload).toHaveTextContent('{"amount":50,"frequency":"weekly","weekday":4}');
  });
});
