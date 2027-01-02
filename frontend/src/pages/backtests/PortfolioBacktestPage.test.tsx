import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { App } from '../../App';
import { apiClient } from '../../api/client';
import type { PortfolioBacktestRun } from '../../types/api';
import { makePortfolioRun } from './backtestFixtures';

vi.mock('../../api/client', () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));

const mockedGet = vi.mocked(apiClient.get);

const NON_DEFAULT_NOTE =
  'This run does not use the default settings. Only a run with default settings counts for the decision about live portfolios.';

const SCHEDULES_TABLE = 'Monthly, weekly and daily rebalancing';

async function renderRun(run: PortfolioBacktestRun) {
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/system/environment')) {
      return Promise.resolve({ data: { backtests_enabled: true } });
    }
    if (url.endsWith('/me')) return Promise.resolve({ data: { user_id: 'user-1' } });
    if (url.endsWith(`/backtests/portfolio/${run.id}`)) return Promise.resolve({ data: run });
    return Promise.resolve({ data: { items: [], total: 0 } });
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/backtests/portfolio/${run.id}`]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByRole('heading', { name: /Portfolio backtest of/ });
}

function row(table: string, name: string): string | null {
  return within(screen.getByRole('table', { name: table })).getByRole('row', {
    name: new RegExp(`^${name} `),
  }).textContent;
}

beforeEach(() => {
  vi.clearAllMocks();
});

it('says in words whether each check passed, with the compared figures', async () => {
  await renderRun(makePortfolioRun());

  const checkOne = screen.getByText(/^1\. The rules return more/).closest('li');
  expect(checkOne).toHaveTextContent('Passed1.');
  expect(checkOne).toHaveTextContent('Return: Main 90.00%, Equal weights 70.00%');
  const checkThree = screen.getByText(/^3\. The rules return more/).closest('li');
  expect(checkThree).toHaveTextContent('Not passed3.');
  expect(checkThree).toHaveTextContent('Return: Main 90.00%, SPY 100.00%');
});

it('shows no note for a run with default settings', async () => {
  await renderRun(makePortfolioRun());

  expect(screen.queryByText(NON_DEFAULT_NOTE)).not.toBeInTheDocument();
});

it('notes that a run with changed settings does not count for the decision', async () => {
  const run = makePortfolioRun();
  await renderRun({ ...run, settings: { ...run.settings, is_default: false } });

  expect(screen.getByText(NON_DEFAULT_NOTE)).toBeInTheDocument();
});

it('shows what the indicators changed without calling a variant better', async () => {
  await renderRun(makePortfolioRun());

  const table = 'Effect of the indicators';
  expect(row(table, 'Return')).toBe('Return90.00%120.00%-30.00 pp');
  expect(row(table, 'Largest drawdown')).toBe('Largest drawdown20.00%35.00%-15.00 pp');
  expect(row(table, 'Costs')).toBe('Costs$86.50$70.00+$16.50');
  expect(screen.getByText(/For information, not a check\. Differences are main minus/)).toBeInTheDocument();
});

it('lists the figures of all variants and comparisons with the main variant first', async () => {
  await renderRun(makePortfolioRun());

  const names = within(screen.getByRole('table', { name: 'Figures' }))
    .getAllByRole('rowheader')
    .map((header) => header.textContent);
  expect(names).toEqual([
    'Main',
    'Broader (20% of the stocks)',
    'Shorter look-back (126 days)',
    'Without indicators',
    'Equal weights',
    'SPY',
    'Main at 10 bps slippage',
    'Equal weights at 10 bps slippage',
  ]);
  expect(row('Figures', 'SPY')).toContain('+100.00%');
});

it.each([
  { universe: 'sp_midcap_400', name: 'S&P MidCap 400', fundKey: 'mdy', fund: 'MDY' },
  { universe: 'sp_smallcap_600', name: 'S&P SmallCap 600', fundKey: 'ijr', fund: 'IJR' },
] as const)('compares a run on the $name with $fund', async ({ universe, name, fundKey, fund }) => {
  const run = makePortfolioRun({ universe });
  const { result } = run;
  if (result === null) throw new Error('The run has no result');
  const series = result.series.map((entry) =>
    entry.series === 'spy' ? { ...entry, series: fundKey } : entry,
  );
  await renderRun({ ...run, result: { ...result, series } });

  expect(screen.getByText(name)).toBeInTheDocument();
  expect(row('Figures', fund)).toContain('+100.00%');
  expect(
    screen.getByLabelText(`Value of the variants, equal weights and ${fund} over time`),
  ).toBeInTheDocument();
});

it('lists monthly, weekly and daily below each other for both versions', async () => {
  await renderRun(makePortfolioRun());

  const names = within(screen.getByRole('table', { name: SCHEDULES_TABLE }))
    .getAllByRole('rowheader')
    .map((header) => header.textContent);
  expect(names).toEqual([
    'With indicators, monthly',
    'With indicators, weekly',
    'With indicators, daily',
    'Without indicators, monthly',
    'Without indicators, weekly',
    'Without indicators, daily',
  ]);
  expect(row(SCHEDULES_TABLE, 'With indicators, weekly')).toBe(
    'With indicators, weekly+95.00%+8.00%18.00%+45.00%+34.00%250.00%410$210.25+78.00%',
  );
});

it('says when another schedule is worth considering', async () => {
  await renderRun(makePortfolioRun());

  expect(screen.getByText(/makes a lucky result more likely/)).toHaveTextContent(
    'only worth considering if it returned more than the monthly one of the same version in both halves of the period and at 10 bps slippage',
  );
});

it('leaves out the schedules of a run that did not simulate them', async () => {
  const run = makePortfolioRun();
  if (!run.result) throw new Error('The fixture has no result');
  await renderRun({ ...run, result: { ...run.result, schedules: [] } });

  expect(screen.queryByRole('heading', { name: SCHEDULES_TABLE })).not.toBeInTheDocument();
  expect(screen.getByRole('table', { name: 'Figures' })).toBeInTheDocument();
});

it('marks a partly covered year', async () => {
  await renderRun(makePortfolioRun());

  const years = screen.getByRole('table', { name: 'Returns per calendar year' });
  expect(within(years).getByRole('columnheader', { name: '2025*' })).toBeInTheDocument();
  expect(within(years).getByRole('columnheader', { name: '2026' })).toBeInTheDocument();
  expect(screen.getByText('Years marked with * are only partly covered.')).toBeInTheDocument();
});

it('states the limits and shows the values over time', async () => {
  await renderRun(makePortfolioRun());

  expect(screen.getByRole('complementary', { name: 'Limits of these results' })).toHaveTextContent(
    'Today’s stock list is used for the whole period.',
  );
  expect(screen.getByRole('img', { name: /over time/ })).toBeInTheDocument();
});

it('downloads the report', async () => {
  await renderRun(makePortfolioRun());

  await userEvent.click(screen.getByRole('button', { name: 'Download report' }));

  expect(mockedGet).toHaveBeenCalledWith(
    '/api/v1/backtests/9f8e7d6c-0000-4000-8000-000000000000/report',
    expect.objectContaining({ responseType: 'blob' }),
  );
});

it('shows the progress of a running backtest and no result', async () => {
  await renderRun(
    makePortfolioRun({
      status: 'running',
      step: 'Simulating SPY',
      combinations_done: 5,
      result: null,
    }),
  );

  expect(screen.getByText(/5 of 17 simulations · Simulating SPY/)).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Decision checks' })).not.toBeInTheDocument();
});

it('shows why a run failed and no result', async () => {
  await renderRun(
    makePortfolioRun({ status: 'failed', error: 'No price data for SPY', result: null }),
  );

  expect(screen.getByText('No price data for SPY')).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Decision checks' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Download report' })).not.toBeInTheDocument();
});
