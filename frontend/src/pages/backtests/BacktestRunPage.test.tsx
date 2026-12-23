import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { apiClient } from '../../api/client';
import type { BacktestRun } from '../../types/api';
import { BacktestRunPage } from './BacktestRunPage';
import { makeRun } from './backtestFixtures';

vi.mock('../../api/client', () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));

const mockedGet = vi.mocked(apiClient.get);

async function renderRun(run: BacktestRun) {
  mockedGet.mockImplementation((url: string) =>
    Promise.resolve({ data: url.endsWith('/me') ? { user_id: 'user-1' } : run }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/backtests/${run.id}`]}>
        <Routes>
          <Route path="backtests/:runId" element={<BacktestRunPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByRole('heading', { name: /Backtest of/ });
}

/** The text of every table row after the two header rows. */
function rows(): readonly string[] {
  return within(screen.getByRole('table'))
    .getAllByRole('row')
    .slice(2)
    .map((row) =>
      within(row)
        .getAllByRole('cell')
        .map((cell) => cell.textContent)
        .join(' | '),
    );
}

beforeEach(() => {
  vi.clearAllMocks();
});

it('lists the combinations in the server’s ranking with both periods and buy-and-hold', async () => {
  await renderRun(makeRun());

  expect(rows()).toEqual([
    '1 | RSI course | 1 hour | +12.00% | +8.00% | +7.00% | 5.00% | 40 | -3.00% | +2.00% | — | 5.00% | 40',
    '2 | RSI course | 1 day | +5.00% | — | — | 5.00% | 40 | +1.00% | — | — | 5.00% | 40',
    '3 | RSI course | 5 minutes | -20.00% | — | — | 5.00% | 40 | -10.00% | — | — | 5.00% | 40',
  ]);
});

it('filters by bar size and keeps the overall rank', async () => {
  await renderRun(makeRun());

  await userEvent.selectOptions(screen.getByLabelText('Bar size'), '1 day');

  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toMatch(/^2 \| RSI course \| 1 day/);
});

it('links a combination to its result', async () => {
  await renderRun(makeRun());

  expect(screen.getAllByRole('link', { name: 'RSI course' })[0]).toHaveAttribute(
    'href',
    '/backtests/0a1b2c3d-0000-4000-8000-000000000000/results/result-selection',
  );
});

it('states the limits and the stocks with incomplete prices', async () => {
  const entry = { bar_size: '1Day', last_day: null, days: 0, bars: 0 } as const;
  await renderRun(
    makeRun({
      coverage: [
        { ...entry, ticker: 'AAPL', first_day: null, starts_late: false },
        { ...entry, ticker: 'MSFT', first_day: '2026-03-02', starts_late: true },
      ],
    }),
  );

  const limits = screen.getByRole('complementary', { name: 'Limits of these results' });
  expect(limits).toHaveTextContent('Only today’s stock list is tested.');
  expect(limits).toHaveTextContent('AAPL, 1 day: no prices');
  expect(limits).toHaveTextContent('MSFT, 1 day: prices only from 02.03.2026');
});

it('offers the report of a succeeded run', async () => {
  await renderRun(makeRun());

  await userEvent.click(screen.getByRole('button', { name: 'Download report' }));

  expect(mockedGet).toHaveBeenCalledWith(
    '/api/v1/backtests/0a1b2c3d-0000-4000-8000-000000000000/report',
    expect.objectContaining({ responseType: 'blob' }),
  );
});

it.each(['queued', 'running', 'failed', 'cancelled'] as const)(
  'offers no report for a %s run',
  async (status) => {
    await renderRun(makeRun({ status }));

    expect(screen.queryByRole('button', { name: 'Download report' })).not.toBeInTheDocument();
  },
);
