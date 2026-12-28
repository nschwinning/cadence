import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { apiClient } from '../../api/client';
import type { EnvironmentStatus } from '../../types/api';
import { NewPortfolioForm } from './NewPortfolioForm';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);

const ENVIRONMENT: EnvironmentStatus = {
  environment: 'QA',
  configured_mode: 'paper',
  account_mode: 'paper',
  mismatch: false,
  trading_enabled: true,
  reason: null,
  backtests_enabled: true,
  rules_portfolios_offered: true,
};

function renderForm(environment: EnvironmentStatus = ENVIRONMENT) {
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/environment')) return Promise.resolve({ data: environment });
    if (url.endsWith('/paper-trading/benchmarks')) {
      return Promise.resolve({ data: [{ id: 'SP500', name: 'S&P 500' }] });
    }
    if (url.endsWith('/paper-trading/models')) {
      return Promise.resolve({ data: [{ id: 'gpt-5-mini', name: 'GPT-5 Mini' }] });
    }
    // The build event stays queued.
    return Promise.resolve({ data: { id: 'evt-1', status: 'queued' } });
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <NewPortfolioForm />
    </QueryClientProvider>,
  );
}

async function chooseRules(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('radio', { name: /Technical rules/ }));
}

describe('NewPortfolioForm', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('offers only the AI form where rules are not offered', async () => {
    renderForm({ ...ENVIRONMENT, rules_portfolios_offered: false });

    await vi.waitFor(() =>
      expect(mockedGet.mock.calls.some(([url]) => url.endsWith('/environment'))).toBe(true),
    );
    expect(screen.getByRole('heading', { name: /Build an AI portfolio/ })).toBeInTheDocument();
    expect(screen.queryByText('Who manages the portfolio?')).not.toBeInTheDocument();
    expect(screen.queryByText(/technical rules/i)).not.toBeInTheDocument();
  });

  it('preselects AI and says that the choice is final', async () => {
    renderForm();

    expect(await screen.findByRole('radio', { name: 'AI' })).toBeChecked();
    expect(screen.getByText('This choice cannot be changed later.')).toBeInTheDocument();
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
  });

  it('shows technical rules without a warning', async () => {
    const user = userEvent.setup();
    renderForm();

    await chooseRules(user);

    expect(
      screen.getByRole('heading', { name: 'Build a rules-based portfolio' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    expect(screen.queryByText(/experiment/i)).not.toBeInTheDocument();
  });

  it('builds with the default values', async () => {
    const user = userEvent.setup();
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    renderForm();

    await chooseRules(user);
    expect(screen.getByRole('radio', { name: 'With indicators' })).toBeChecked();
    expect(screen.getByRole('radio', { name: 'Monthly' })).toBeChecked();
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/portfolios/rules', {
      rule_version: 'with_indicators',
      rebalance_cadence: 'monthly',
      allocated_capital: 10000,
      include_watchlist: false,
      benchmark: 'SP500',
      stop_loss_enabled: false,
      stop_loss_pct: null,
      churn_control_enabled: true,
      churn_min_trade_usd: 100,
      churn_drift_band_pct: 0.02,
      churn_min_holding_days: 0,
    });
  });

  it('explains and sends the watchlist option', async () => {
    const user = userEvent.setup();
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    renderForm();

    await chooseRules(user);
    const option = screen.getByRole('checkbox', { name: 'Include watchlist assets' });
    expect(option).toHaveAccessibleDescription(/price, turnover and market cap/);
    expect(option).toHaveAccessibleDescription(/cannot be changed later/);
    await user.click(option);
    expect(screen.getByText(/and the watchlist stocks that count/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/portfolios/rules',
      expect.objectContaining({ include_watchlist: true }),
    );
  });

  it('describes and sends the version without indicators', async () => {
    const user = userEvent.setup();
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    renderForm();

    await chooseRules(user);
    expect(screen.getByText(/positive MACD histogram/)).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Without indicators' }));
    expect(screen.queryByText(/positive MACD histogram/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/portfolios/rules',
      expect.objectContaining({ rule_version: 'without_indicators' }),
    );
  });

  it('describes and sends a daily schedule', async () => {
    const user = userEvent.setup();
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    renderForm();

    await chooseRules(user);
    expect(screen.getByText(/stocks only and trades once a month/)).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Daily' }));
    expect(screen.getByText(/stocks only and trades every trading day/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/portfolios/rules',
      expect.objectContaining({ rebalance_cadence: 'daily' }),
    );
  });

  it('refuses less than the minimum capital', async () => {
    const user = userEvent.setup();
    renderForm();

    await chooseRules(user);
    const capital = screen.getByLabelText('Capital ($)');
    await user.clear(capital);
    await user.type(capital, '4999');
    expect(screen.getByRole('button', { name: 'Build portfolio' })).toBeDisabled();
    await user.clear(capital);
    await user.type(capital, '5000');
    expect(screen.getByRole('button', { name: 'Build portfolio' })).toBeEnabled();
  });
});
