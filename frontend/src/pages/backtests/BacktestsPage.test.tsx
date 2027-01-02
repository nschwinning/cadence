import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError, AxiosHeaders } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import { apiClient } from '../../api/client';
import {
  CRYPTO,
  EMPTY_MIDCAP,
  MIDCAP,
  SMALLCAP,
  SP500,
  UNIVERSES_URL,
} from '../../lib/universeFixtures';
import type { BacktestListItem, Universe } from '../../types/api';
import { BacktestsPage } from './BacktestsPage';
import {
  OPTIONS,
  makePortfolioRun,
  makePortfolioSummary,
  makeRun,
  makeRunSummary,
} from './backtestFixtures';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedDelete = vi.mocked(apiClient.delete);

const PRESETS = [
  { key: 'rsi_course', display_name: 'RSI course', description: 'Buys oversold stocks.' },
  { key: 'turtle', display_name: 'Turtle', description: 'Buys breakouts.' },
];

let runs: BacktestListItem[] = [];
let universes: readonly Universe[] = [SP500, MIDCAP, SMALLCAP, CRYPTO];

function rejection(detail: string): AxiosError {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError('rejected', 'ERR_BAD_REQUEST', config, undefined, {
    status: 422,
    statusText: '',
    headers: {},
    config,
    data: { detail },
  });
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <BacktestsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function openForm() {
  await userEvent.click(screen.getByRole('button', { name: 'New backtest' }));
  await screen.findByRole('checkbox', { name: 'RSI course' });
}

async function openPortfolioForm() {
  await openForm();
  await userEvent.click(screen.getByRole('radio', { name: 'Portfolio backtest' }));
}

beforeEach(() => {
  vi.clearAllMocks();
  runs = [];
  universes = [SP500, MIDCAP, SMALLCAP, CRYPTO];
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/backtests/options')) return Promise.resolve({ data: OPTIONS });
    if (url.endsWith('/bots/presets')) return Promise.resolve({ data: PRESETS });
    if (url.endsWith('/backtests')) {
      return Promise.resolve({ data: { items: runs, total: runs.length } });
    }
    if (url.endsWith('/me')) return Promise.resolve({ data: { user_id: 'user-1' } });
    if (url === UNIVERSES_URL) return Promise.resolve({ data: universes });
    return Promise.reject(rejection(`Unexpected request: ${url}`));
  });
});

describe('list', () => {
  it('shows a run with its best combination and that combination’s test result', async () => {
    runs = [makeRunSummary()];
    renderPage();

    const row = (await screen.findByText('RSI course · 1 hour')).closest('tr');
    expect(row).toHaveTextContent('22.12.2025 – 21.12.2026');
    expect(row).toHaveTextContent('5 minutes, 1 hour, 1 day');
    expect(row).toHaveTextContent('Selection +12.00% · Test -3.00%');
  });

  it('marks each run with its type and links to the matching page', async () => {
    const botRun = makeRunSummary();
    const portfolioRun = makePortfolioSummary({ universe: 'sp_midcap_400' });
    runs = [portfolioRun, botRun];
    renderPage();

    const botRow = (await screen.findByRole('cell', { name: 'Bots' })).closest('tr');
    const portfolioRow = screen
      .getByRole('cell', { name: 'Portfolio · S&P MidCap 400' })
      .closest('tr');
    if (!botRow || !portfolioRow) throw new Error('A run is missing in the list');
    expect(within(botRow).getByRole('link')).toHaveAttribute('href', `/backtests/${botRun.id}`);
    expect(within(portfolioRow).getByRole('link')).toHaveAttribute(
      'href',
      `/backtests/portfolio/${portfolioRun.id}`,
    );
  });

  it('counts the simulations of a running portfolio backtest', async () => {
    runs = [
      makePortfolioSummary({ status: 'running', step: 'Simulating SPY', combinations_done: 5 }),
    ];
    renderPage();

    expect(await screen.findByText(/5 of 17 simulations · Simulating SPY/)).toBeInTheDocument();
  });

  it('shows what a running backtest is doing', async () => {
    runs = [
      makeRunSummary({
        status: 'running',
        step: 'Loading prices',
        combinations_done: 1,
        best: null,
      }),
    ];
    renderPage();

    expect(await screen.findByText(/1 of 3 combinations · Loading prices/)).toBeInTheDocument();
  });

  it('shows why a run failed', async () => {
    runs = [makeRunSummary({ status: 'failed', error: 'No price data', best: null })];
    renderPage();

    expect(await screen.findByText('No price data')).toBeInTheDocument();
  });

  it('cancels a running backtest', async () => {
    runs = [makeRunSummary({ status: 'running' })];
    mockedPost.mockResolvedValue({ data: makeRun({ status: 'cancelled' }) });
    renderPage();

    await userEvent.click(await screen.findByRole('button', { name: 'Cancel' }));

    expect(mockedPost).toHaveBeenCalledWith(`/api/v1/backtests/${runs[0]?.id}/cancel`);
  });

  it('deletes a run only after confirmation', async () => {
    runs = [makeRunSummary()];
    mockedDelete.mockResolvedValue({});
    renderPage();

    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    expect(mockedDelete).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    expect(mockedDelete).toHaveBeenCalledWith(`/api/v1/backtests/${runs[0]?.id}`);
  });

  it('offers no actions on another user’s run', async () => {
    runs = [makeRunSummary({ owner_user_id: 'user-2' })];
    renderPage();

    await screen.findByText('RSI course · 1 hour');
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument(),
    );
  });
});

describe('start form', () => {
  it('starts a run with the defaults and shows it in the list', async () => {
    const queued = makeRun({ status: 'queued', combinations_done: 0, best: null });
    mockedPost.mockImplementation(() => {
      runs = [queued];
      return Promise.resolve({ data: queued });
    });
    renderPage();
    await openForm();

    await userEvent.click(screen.getByRole('checkbox', { name: 'RSI course' }));
    await userEvent.click(screen.getByRole('button', { name: 'Start backtest' }));

    expect(await screen.findByText(/0 of 3 combinations/)).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedPost).toHaveBeenCalledWith('/api/v1/backtests', {
      preset_keys: ['rsi_course'],
      bar_sizes: ['5Min', '1Hour', '1Day'],
      tickers: null,
      universe: 'sp500',
      start: '2025-12-22',
      end: '2026-12-21',
      initial_capital: 10_000,
      test_share: 0.3,
      fee_bps: 0,
      slippage_bps: 3,
      feed: 'iex',
    });
  });

  it('shows the server’s reason and keeps the entries after a rejection', async () => {
    mockedPost.mockRejectedValue(rejection('The period must end before today'));
    renderPage();
    await openForm();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Turtle' }));
    const capital = screen.getByLabelText('Capital (USD)');
    await userEvent.clear(capital);
    await userEvent.type(capital, '25000');

    await userEvent.click(screen.getByRole('button', { name: 'Start backtest' }));

    expect(await screen.findByText('The period must end before today')).toBeInTheDocument();
    expect(capital).toHaveValue(25_000);
    expect(screen.getByRole('checkbox', { name: 'Turtle' })).toBeChecked();
  });

  it('cannot be submitted without a preset', async () => {
    renderPage();
    await openForm();

    expect(screen.getByRole('button', { name: 'Start backtest' })).toBeDisabled();
  });

  it('cannot be submitted with an empty number', async () => {
    renderPage();
    await openForm();
    await userEvent.click(screen.getByRole('checkbox', { name: 'RSI course' }));

    await userEvent.clear(screen.getByLabelText('Fee per order (bps)'));

    expect(screen.getByRole('button', { name: 'Start backtest' })).toBeDisabled();
  });

  it('selects and clears all presets at once', async () => {
    renderPage();
    await openForm();
    const presets = screen.getByRole('group', { name: /Presets/ });

    await userEvent.click(within(presets).getByRole('button', { name: 'Select all' }));
    expect(screen.getByRole('checkbox', { name: 'Turtle' })).toBeChecked();

    await userEvent.click(within(presets).getByRole('button', { name: 'Clear all' }));
    expect(screen.getByRole('checkbox', { name: 'Turtle' })).not.toBeChecked();
  });

  it('tests all stocks of the chosen universe', async () => {
    mockedPost.mockResolvedValue({ data: makeRun() });
    renderPage();
    await openForm();
    await userEvent.click(screen.getByRole('checkbox', { name: 'RSI course' }));

    await userEvent.selectOptions(screen.getByLabelText('Universe'), 'sp_midcap_400');
    await userEvent.click(screen.getByRole('button', { name: 'Start backtest' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/backtests',
      expect.objectContaining({ tickers: null, universe: 'sp_midcap_400' }),
    );
  });

  it('warns about a run above the work limit', async () => {
    universes = [{ ...SP500, eligible_stocks: 10_000 }, MIDCAP];
    renderPage();
    await openForm();

    await userEvent.click(screen.getByRole('checkbox', { name: 'RSI course' }));

    expect(await screen.findByText(/This will probably be rejected/)).toBeInTheDocument();
  });
});

describe('portfolio start form', () => {
  it('starts a run with the defaults and shows it as a portfolio run', async () => {
    const queued = makePortfolioRun({ status: 'queued', combinations_done: 0, result: null });
    mockedPost.mockImplementation(() => {
      runs = [queued];
      return Promise.resolve({ data: queued });
    });
    renderPage();
    await openPortfolioForm();

    await userEvent.click(screen.getByRole('button', { name: 'Start backtest' }));

    expect(await screen.findByRole('cell', { name: 'Portfolio · S&P 500' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedPost).toHaveBeenCalledWith('/api/v1/backtests/portfolio', {
      universe: 'sp500',
      start: '2017-02-01',
      end: '2026-12-21',
      initial_capital: 10_000,
      fee_bps: 0,
      slippage_bps: 3,
      feed: 'sip',
    });
  });

  it('shows the server’s reason and keeps the entries after a rejection', async () => {
    mockedPost.mockRejectedValue(rejection('Only 12 stocks are eligible, at least 30 are needed'));
    renderPage();
    await openPortfolioForm();
    const capital = screen.getByLabelText('Capital (USD)');
    await userEvent.clear(capital);
    await userEvent.type(capital, '25000');

    await userEvent.click(screen.getByRole('button', { name: 'Start backtest' }));

    expect(
      await screen.findByText('Only 12 stocks are eligible, at least 30 are needed'),
    ).toBeInTheDocument();
    expect(capital).toHaveValue(25_000);
    expect(screen.getByRole('radio', { name: 'Portfolio backtest' })).toBeChecked();
  });

  it.each([
    { universe: MIDCAP, fund: 'MDY' },
    { universe: SMALLCAP, fund: 'IJR' },
  ])('starts a run on the $universe.name and names $fund', async ({ universe, fund }) => {
    mockedPost.mockResolvedValue({ data: makePortfolioRun() });
    renderPage();
    await openPortfolioForm();
    expect(screen.getByText(/compared with SPY/)).toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'Crypto' })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('radio', { name: universe.name }));
    expect(screen.getByText(new RegExp(`compared with ${fund}`))).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Start backtest' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/backtests/portfolio',
      expect.objectContaining({ universe: universe.key }),
    );
  });

  it.each([
    { midcap: { ...MIDCAP, eligible_stocks: 29 }, reason: /29 eligible stocks\. At least 30/ },
    { midcap: EMPTY_MIDCAP, reason: /Has no stocks yet/ },
  ])('disables a universe that is too small and says why: $reason', async (example) => {
    universes = [SP500, example.midcap];
    renderPage();
    await openPortfolioForm();

    const midcap = screen.getByRole('radio', { name: 'S&P MidCap 400' });
    await waitFor(() => expect(midcap).toBeDisabled());
    expect(midcap).toHaveAccessibleDescription(example.reason);
  });

  it('describes the rules and the four fixed variants', async () => {
    renderPage();
    await openPortfolioForm();

    expect(screen.getByRole('heading', { name: 'The rules' })).toBeInTheDocument();
    for (const variant of ['Main:', 'Broader:', 'Shorter look-back:', 'Without indicators:']) {
      expect(screen.getByText(variant)).toBeInTheDocument();
    }
  });

  it('names the three schedules and offers no field for them', async () => {
    renderPage();
    await openPortfolioForm();

    expect(screen.getByText(/after the last close of each month/)).toBeInTheDocument();
    expect(screen.getByText(/also simulated with weekly and with daily/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/schedule|weekly|daily|monthly/i)).not.toBeInTheDocument();
  });

  it('moves the default start when the price source changes', async () => {
    renderPage();
    await openPortfolioForm();

    await userEvent.selectOptions(screen.getByLabelText('Price source'), 'iex');

    expect(screen.getByLabelText('From')).toHaveValue('2021-08-02');
  });

  it('cannot be submitted with less than the minimum capital', async () => {
    renderPage();
    await openPortfolioForm();
    const capital = screen.getByLabelText('Capital (USD)');
    await userEvent.clear(capital);
    await userEvent.type(capital, '4999');

    expect(screen.getByRole('button', { name: 'Start backtest' })).toBeDisabled();
  });
});
