import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { apiClient } from '../../api/client';
import { SavingsPlanCard } from './SavingsPlanCard';
import type {
  PaperTradingSession,
  SavingsPlan,
  SavingsPlanPayment,
} from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedPut = vi.mocked(apiClient.put);
const mockedDelete = vi.mocked(apiClient.delete);

const URL = '/api/v1/paper-trading/sessions/sess-1/savings-plan';

const PLAN: SavingsPlan = {
  id: 'plan-1',
  session_id: 'sess-1',
  amount: 50,
  frequency: 'monthly',
  weekday: null,
  day_of_month: 1,
  active: true,
  next_payment_date: '2027-03-01',
  created_at: '2026-12-17T00:00:00Z',
  updated_at: '2026-12-17T00:00:00Z',
};

function makeSession(overrides: Partial<PaperTradingSession> = {}): PaperTradingSession {
  return {
    id: 'sess-1',
    strategy_key: 'ai_buy_hold',
    status: 'active',
    archived_at: null,
    savings_plan: null,
    ...overrides,
  } as PaperTradingSession;
}

function payment(overrides: Partial<SavingsPlanPayment>): SavingsPlanPayment {
  return {
    id: 'pay-1',
    session_id: 'sess-1',
    payment_date: '2027-02-01',
    amount: 50,
    outcome: 'booked',
    created_at: '2027-02-01T14:00:00Z',
    ...overrides,
  };
}

function renderCard(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrap = (node: ReactNode) => (
    <QueryClientProvider client={queryClient}>{node}</QueryClientProvider>
  );
  const utils = render(wrap(ui));
  return { ...utils, rerender: (next: ReactNode) => utils.rerender(wrap(next)) };
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedGet.mockResolvedValue({ data: [] });
});

describe('SavingsPlanCard', () => {
  it('shows the plan schedule, status and next payment date', () => {
    renderCard(<SavingsPlanCard session={makeSession({ savings_plan: PLAN })} canAct />);

    expect(screen.getByText('$50 monthly on day 1')).toBeInTheDocument();
    expect(screen.getByText('Active')).toBeInTheDocument();
    expect(screen.getByText('2027-03-01')).toBeInTheDocument();
    expect(
      screen.getByText(/invested at its next\s+scheduled rebalance/),
    ).toBeInTheDocument();
  });

  it('lists a skipped payment with its reason in text', async () => {
    mockedGet.mockResolvedValue({
      data: [
        payment({ id: 'pay-2', payment_date: '2027-02-01', outcome: 'skipped_insufficient_capital' }),
        payment({ id: 'pay-1', payment_date: '2027-01-01' }),
      ],
    });
    renderCard(<SavingsPlanCard session={makeSession({ savings_plan: PLAN })} canAct />);

    const rows = await screen.findAllByRole('row');
    expect(within(rows[1]).getByText('2027-02-01')).toBeInTheDocument();
    expect(
      within(rows[1]).getByText('Skipped — not enough free capital in the account'),
    ).toBeInTheDocument();
    expect(within(rows[2]).getByText('Booked')).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith(`${URL}/payments`, { params: { limit: 10 } });
  });

  it('sets up a $25 weekly plan on Friday', async () => {
    mockedPost.mockResolvedValue({
      data: { ...PLAN, amount: 25, frequency: 'weekly', weekday: 4, day_of_month: null },
    });
    const user = userEvent.setup();
    const { rerender } = renderCard(<SavingsPlanCard session={makeSession()} canAct />);

    expect(screen.getByText('No savings plan.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Set up savings plan' }));
    await user.type(screen.getByLabelText('Amount ($)'), '25');
    await user.click(screen.getByRole('radio', { name: 'Weekly' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Weekday' }), 'Friday');
    await user.click(screen.getByRole('button', { name: 'Save plan' }));

    expect(mockedPost).toHaveBeenCalledWith(URL, {
      amount: 25,
      frequency: 'weekly',
      weekday: 4,
    });

    // The refreshed session carries the new plan.
    const created: SavingsPlan = {
      ...PLAN,
      amount: 25,
      frequency: 'weekly',
      weekday: 4,
      day_of_month: null,
      next_payment_date: '2026-12-18',
    };
    rerender(<SavingsPlanCard session={makeSession({ savings_plan: created })} canAct />);
    expect(screen.getByText('$25 weekly on Friday')).toBeInTheDocument();
    expect(screen.getByText('Active')).toBeInTheDocument();
    expect(screen.getByText('2026-12-18')).toBeInTheDocument();
  });

  it('pauses an active plan and offers Resume once paused', async () => {
    mockedPut.mockResolvedValue({ data: { ...PLAN, active: false } });
    const user = userEvent.setup();
    const { rerender } = renderCard(
      <SavingsPlanCard session={makeSession({ savings_plan: PLAN })} canAct />,
    );

    await user.click(screen.getByRole('button', { name: 'Pause' }));
    expect(mockedPut).toHaveBeenCalledWith(URL, {
      amount: 50,
      frequency: 'monthly',
      day_of_month: 1,
      active: false,
    });

    rerender(
      <SavingsPlanCard session={makeSession({ savings_plan: { ...PLAN, active: false } })} canAct />,
    );
    expect(screen.getByText('Paused')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Resume' })).toBeInTheDocument();
  });

  it('edits the plan with the same fields', async () => {
    mockedPut.mockResolvedValue({ data: { ...PLAN, amount: 75 } });
    const user = userEvent.setup();
    renderCard(<SavingsPlanCard session={makeSession({ savings_plan: PLAN })} canAct />);

    await user.click(screen.getByRole('button', { name: 'Edit' }));
    const amount = screen.getByLabelText('Amount ($)');
    expect(amount).toHaveValue(50);
    await user.clear(amount);
    await user.type(amount, '75');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));

    expect(mockedPut).toHaveBeenCalledWith(URL, {
      amount: 75,
      frequency: 'monthly',
      day_of_month: 1,
      active: true,
    });
  });

  it('asks before removing, keeps the plan on cancel, and removes on confirm', async () => {
    mockedDelete.mockResolvedValue({ data: undefined });
    const user = userEvent.setup();
    renderCard(<SavingsPlanCard session={makeSession({ savings_plan: PLAN })} canAct />);

    await user.click(screen.getByRole('button', { name: 'Remove' }));
    const dialog = screen.getByRole('alertdialog');
    expect(dialog).toHaveTextContent('Past payments are kept.');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(mockedDelete).not.toHaveBeenCalled();
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Remove' }));
    await user.click(screen.getByRole('button', { name: 'Remove plan' }));
    expect(mockedDelete).toHaveBeenCalledWith(URL);
  });

  it('shows a viewer the plan and payments without any action', async () => {
    mockedGet.mockResolvedValue({ data: [payment({})] });
    renderCard(
      <SavingsPlanCard session={makeSession({ savings_plan: PLAN })} canAct={false} />,
    );

    expect(screen.getByText('$50 monthly on day 1')).toBeInTheDocument();
    expect(await screen.findByText('Booked')).toBeInTheDocument();
    for (const name of ['Set up savings plan', 'Edit', 'Pause', 'Resume', 'Remove']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
  });

  it('offers no set-up action to a viewer without a plan', () => {
    renderCard(<SavingsPlanCard session={makeSession()} canAct={false} />);
    expect(screen.queryByRole('button', { name: 'Set up savings plan' })).not.toBeInTheDocument();
  });

  it.each([
    ['stopped', { status: 'stopped' }],
    ['archived', { archived_at: '2026-12-01T00:00:00Z' }],
  ])('shows a %s portfolio read-only with no further payments', (word, overrides) => {
    renderCard(
      <SavingsPlanCard session={makeSession({ ...overrides, savings_plan: PLAN })} canAct />,
    );

    expect(screen.getByText(new RegExp(`is ${word}; no\\s+further payments`))).toBeInTheDocument();
    expect(screen.getByText('$50 monthly on day 1')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Remove' })).not.toBeInTheDocument();
  });

  it('offers no set-up action on a stopped portfolio without a plan', () => {
    renderCard(<SavingsPlanCard session={makeSession({ status: 'stopped' })} canAct />);
    expect(screen.queryByRole('button', { name: 'Set up savings plan' })).not.toBeInTheDocument();
  });

  it.each(['technical_rules', 'ranking_rules'])(
    'offers a savings plan on a rules-based portfolio (%s)',
    (strategyKey) => {
      renderCard(<SavingsPlanCard session={makeSession({ strategy_key: strategyKey })} canAct />);
      expect(screen.getByRole('button', { name: 'Set up savings plan' })).toBeInTheDocument();
    },
  );

  it('renders nothing for a session no one manages', () => {
    const { container } = renderCard(
      <SavingsPlanCard session={makeSession({ strategy_key: 'equal_weight' })} canAct />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
