import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { HealthSection } from './HealthSection';
import { apiClient } from '../../api/client';
import type {
  Account,
  AccountPosition,
  AccountPositionStatus,
  DashboardAutomationSummary,
  DashboardTickHealth,
} from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);

const healthyTicks: DashboardTickHealth = {
  latest: {
    ran_at: new Date(Date.now() - 2 * 60_000).toISOString(),
    market_open: true,
    processed: 3,
    skipped: 0,
    failed: 0,
    reconciled: 0,
    error: null,
  },
  stale: false,
  failing_bots: [],
};

function row(symbol: string, status: AccountPositionStatus): AccountPosition {
  return {
    symbol,
    asset_class: 'equity',
    broker_quantity: 1,
    cadence_quantity: 1,
    orphan_quantity: 0,
    market_value: 100,
    status,
    pending_order: false,
    flattenable: false,
    restorable: false,
    restore_quantity: 0,
    write_off_eligible: false,
    write_off_quantity: 0,
    awaiting_booking: false,
    likely_source: null,
    assignment: null,
  };
}

function account(positions: AccountPosition[] = [], unresolved = 0): Account {
  return {
    broker_available: true,
    reason: null,
    account: { cash: 1, buying_power: 1, portfolio_value: 1, currency: 'USD', cash_buying_power: null },
    cash_check: {
      contributors: [],
      committed_total: 0,
      account_cash: 1,
      difference: 1,
      shortfall: false,
      reported_cash: 1,
      short_proceeds: 0,
    },
    open_orders: [],
    positions,
    unresolved_orders: Array.from({ length: unresolved }, (_, i) => ({
      client_order_id: `cad-b-${i}`,
      owner_kind: 'bot',
      owner_label: 'Bot',
      ticker: 'AAPL',
      side: 'buy',
      quantity: 1,
      state: 'submitted',
      broker_status: null,
      error: null,
      created_at: '2026-11-11T14:00:00Z',
    })),
  };
}

function renderHealth(
  ticks: DashboardTickHealth,
  data: Account | Error = account(),
  automation?: DashboardAutomationSummary,
) {
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/paper-trading/models')) {
      return Promise.resolve({
        data: [
          { id: 'gpt-5-mini', name: 'GPT-5 Mini', retired: true },
          { id: 'gpt-6-luna', name: 'GPT-6 Luna', retired: false },
        ],
      });
    }
    return data instanceof Error ? Promise.reject(data) : Promise.resolve({ data });
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <HealthSection tickHealth={ticks} automation={automation} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('HealthSection', () => {
  beforeEach(() => vi.clearAllMocks());

  it('states all healthy when ticks run, no bot fails and the account matches', async () => {
    renderHealth(healthyTicks);

    expect(await screen.findByText('All healthy')).toBeInTheDocument();
    expect(screen.getByTestId('latest-tick')).toHaveTextContent('3 processed, 0 failed');
    expect(screen.getByTestId('consistency')).toHaveTextContent(
      'Account matches Cadence’s records.',
    );
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('warns when ticks have stopped', async () => {
    renderHealth({ ...healthyTicks, stale: true });

    expect(await screen.findByRole('alert')).toHaveTextContent('Bot ticks have stopped');
    expect(screen.queryByText('All healthy')).not.toBeInTheDocument();
  });

  it('shows a crashed last tick with its error', async () => {
    renderHealth({
      ...healthyTicks,
      latest: { ...healthyTicks.latest!, error: 'reconciliation exploded' },
    });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The last tick crashed: reconciliation exploded',
    );
  });

  it('lists failing bots with a link, their count and error', async () => {
    renderHealth({
      ...healthyTicks,
      failing_bots: [
        {
          id: 'b1',
          display_name: 'Turtle Breakout (Algo 25) · MSFT',
          consecutive_failures: 2,
          last_failure_at: '2026-11-11T14:40:00Z',
          last_failure_error: 'Alpaca API error: insufficient buying power',
        },
      ],
    });

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('1 bot is failing');
    expect(alert).toHaveTextContent('2 failed ticks in a row');
    expect(alert).toHaveTextContent('insufficient buying power');
    expect(
      screen.getByRole('link', { name: 'Turtle Breakout (Algo 25) · MSFT' }),
    ).toHaveAttribute('href', '/bots/b1');
  });

  it('counts account inconsistencies and links to the Account page', async () => {
    renderHealth(
      healthyTicks,
      account([row('TSLA', 'short'), row('NVDA', 'short'), row('AAPL', 'matched')], 1),
    );

    const line = await screen.findByTestId('consistency');
    expect(line).toHaveTextContent('2 shorts');
    expect(line).toHaveTextContent('1 unresolved orders');
    expect(line).toHaveTextContent('0 orphans');
    expect(screen.getByRole('link', { name: 'Account →' })).toHaveAttribute('href', '/account');
    expect(screen.queryByText('All healthy')).not.toBeInTheDocument();
  });

  it('says the broker account is unavailable but still shows tick health', async () => {
    renderHealth(healthyTicks, new Error('503'));

    expect(await screen.findByText('Broker account unavailable')).toBeInTheDocument();
    expect(screen.getByTestId('latest-tick')).toHaveTextContent('3 processed');
    expect(screen.queryByText('All healthy')).not.toBeInTheDocument();
  });

  it('says when no tick has been recorded yet', async () => {
    renderHealth({ latest: null, stale: false, failing_bots: [] });

    expect(await screen.findByTestId('latest-tick')).toHaveTextContent('none recorded yet');
  });

  describe('rebalance failures and retired models', () => {
    const automation: DashboardAutomationSummary = {
      latest_run: null,
      in_flight: false,
      failed_in_range: 1,
      next_run_approx: '2026-12-14T14:35:00Z',
      next_run_is_approximate: true,
      failing_sessions: [
        {
          id: 'p1',
          display_name: 'Old Portfolio',
          model: 'gpt-5-mini',
          model_retired: true,
          error: 'model gpt-5-mini not found',
          failed_at: '2026-12-11T14:35:00Z',
        },
      ],
      retired_model_sessions: [
        { id: 'p1', display_name: 'Old Portfolio', model: 'gpt-5-mini' },
        { id: 'p2', display_name: 'Other Old', model: 'gpt-5-mini' },
      ],
    };

    it('lists the failed rebalance with its model and error, and is not healthy', async () => {
      renderHealth(healthyTicks, account(), automation);

      const failures = await screen.findByTestId('rebalance-failures');
      expect(failures).toHaveTextContent('Old Portfolio');
      expect(failures).toHaveTextContent('gpt-5-mini (retired)');
      expect(failures).toHaveTextContent('model gpt-5-mini not found');
      expect(screen.queryByText('All healthy')).not.toBeInTheDocument();
    });

    it('lists retired-model portfolios and migrates them in one step', async () => {
      mockedPost.mockResolvedValue({ data: { migrated_session_ids: ['p1', 'p2'] } });
      renderHealth(healthyTicks, account(), automation);

      const retired = await screen.findByTestId('retired-models');
      expect(retired).toHaveTextContent('2 portfolios use a retired model');
      expect(retired).toHaveTextContent('Other Old');

      const picker = within(retired).getByLabelText(/migrate gpt-5-mini portfolios to/i);
      await within(picker).findByRole('option', { name: 'GPT-6 Luna' });
      // Retired models are not offered as a target.
      expect(within(picker).queryByRole('option', { name: 'GPT-5 Mini' })).toBeNull();
      await userEvent.selectOptions(picker, 'gpt-6-luna');
      await userEvent.click(within(retired).getByRole('button', { name: 'Migrate' }));

      await waitFor(() =>
        expect(mockedPost).toHaveBeenCalledWith('/api/v1/paper-trading/models/migrate', {
          from_model: 'gpt-5-mini',
          to_model: 'gpt-6-luna',
        }),
      );
    });

    it('keeps Migrate disabled until a target is chosen', async () => {
      renderHealth(healthyTicks, account(), automation);
      const retired = await screen.findByTestId('retired-models');
      expect(within(retired).getByRole('button', { name: 'Migrate' })).toBeDisabled();
    });

    it('lists retired-model orchestrators with their own link and migrates them together', async () => {
      mockedPost.mockResolvedValue({
        data: { migrated_session_ids: ['p1'], migrated_orchestrator_ids: ['o1'] },
      });
      renderHealth(healthyTicks, account(), {
        ...automation,
        failing_sessions: [],
        retired_model_sessions: [
          { id: 'p1', display_name: 'Old Portfolio', model: 'gpt-5-mini' },
          { id: 'o1', display_name: 'Core rotation', model: 'gpt-5-mini', kind: 'orchestrator' },
        ],
      });

      const retired = await screen.findByTestId('retired-models');
      expect(retired).toHaveTextContent('2 portfolios and orchestrators use a retired model');
      expect(within(retired).getByRole('link', { name: 'Core rotation' })).toHaveAttribute(
        'href',
        '/orchestrators/o1',
      );
      expect(within(retired).getByRole('link', { name: 'Old Portfolio' })).toHaveAttribute(
        'href',
        '/paper-trading/p1',
      );
      const picker = within(retired).getByLabelText(/portfolios and orchestrators to/i);
      await within(picker).findByRole('option', { name: 'GPT-6 Luna' });
      await userEvent.selectOptions(picker, 'gpt-6-luna');
      await userEvent.click(within(retired).getByRole('button', { name: 'Migrate' }));

      await waitFor(() =>
        expect(mockedPost).toHaveBeenCalledWith('/api/v1/paper-trading/models/migrate', {
          from_model: 'gpt-5-mini',
          to_model: 'gpt-6-luna',
        }),
      );
    });

    it('warns when the recommender model is retired, linking to Admin, and is not healthy', async () => {
      renderHealth(healthyTicks, account(), {
        ...automation,
        failing_sessions: [],
        retired_model_sessions: [],
        recommender_model_retired: { model: 'gpt-5-mini' },
      });

      const warning = await screen.findByTestId('retired-recommender');
      expect(warning).toHaveTextContent('The recommender model is retired');
      expect(warning).toHaveTextContent('gpt-5-mini');
      expect(within(warning).getByRole('link', { name: 'Change it in Admin' })).toHaveAttribute(
        'href',
        '/admin#recommender-model',
      );
      expect(screen.queryByText('All healthy')).not.toBeInTheDocument();
    });

    it('shows no recommender warning when the field is absent or null', async () => {
      renderHealth(healthyTicks, account(), {
        ...automation,
        failing_sessions: [],
        retired_model_sessions: [],
        recommender_model_retired: null,
      });
      expect(await screen.findByText('All healthy')).toBeInTheDocument();
      expect(screen.queryByTestId('retired-recommender')).not.toBeInTheDocument();
    });

    it('stays healthy when nothing fails and no model is retired', async () => {
      renderHealth(healthyTicks, account(), {
        ...automation,
        failing_sessions: [],
        retired_model_sessions: [],
      });
      expect(await screen.findByText('All healthy')).toBeInTheDocument();
    });
  });
});
