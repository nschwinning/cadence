import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { apiClient } from '../../api/client';
import { BacktestResultPage } from './BacktestResultPage';
import { makeResult, makeTrade } from './backtestFixtures';

vi.mock('../../api/client', () => ({ apiClient: { get: vi.fn() } }));

const mockedGet = vi.mocked(apiClient.get);
const RUN = '0a1b2c3d-0000-4000-8000-000000000000';

function tradesRequest(resultId: string, params: Record<string, unknown>) {
  return [`/api/v1/backtests/${RUN}/results/${resultId}/trades`, { params }] as const;
}

async function renderResult() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/backtests/${RUN}/results/result-selection`]}>
        <Routes>
          <Route path="backtests/:runId/results/:resultId" element={<BacktestResultPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByText('Take-profit reached');
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedGet.mockImplementation((url: string) =>
    Promise.resolve({
      data: url.endsWith('/trades') ? { items: [makeTrade()], total: 45 } : makeResult(),
    }),
  );
});

it('shows the figures of both periods side by side', async () => {
  await renderResult();

  expect(screen.getByRole('row', { name: /^Return \+12.00% -3.00%$/ })).toBeInTheDocument();
  expect(
    screen.getByRole('row', { name: /^Return of holding these stocks \+8.00% \+2.00%$/ }),
  ).toBeInTheDocument();
  expect(screen.getByRole('row', { name: /^Median holding time 2.0 h 2.0 h$/ })).toBeInTheDocument();
});

it('shows a trade with entry, exit, reason and result', async () => {
  await renderResult();

  const row = screen.getByText('Take-profit reached').closest('tr');
  expect(row).toHaveTextContent('RSI below 30');
  expect(row).toHaveTextContent('$200.00');
  expect(row).toHaveTextContent('$210.00');
  expect(row).toHaveTextContent('$49.40');
});

it('says that a position was still open at the end', async () => {
  mockedGet.mockImplementation((url: string) =>
    Promise.resolve({
      data: url.endsWith('/trades')
        ? {
            items: [makeTrade(), makeTrade({ id: 2, exit_at: null, exit_price: null })],
            total: 2,
          }
        : makeResult(),
    }),
  );
  await renderResult();

  expect(screen.getByText('Still open at the end')).toBeInTheDocument();
});

it('shows only the chosen stock’s trades, from the first page', async () => {
  await renderResult();
  await userEvent.click(screen.getByRole('button', { name: 'Next page' }));

  await userEvent.click(screen.getByRole('button', { name: 'MSFT' }));

  expect(await screen.findByRole('heading', { name: 'Trades of MSFT' })).toBeInTheDocument();
  expect(mockedGet).toHaveBeenLastCalledWith(
    ...tradesRequest('result-selection', { limit: 20, offset: 0, ticker: 'MSFT' }),
  );
});

it('pages through the trades', async () => {
  await renderResult();

  await userEvent.click(screen.getByRole('button', { name: 'Next page' }));

  expect(mockedGet).toHaveBeenLastCalledWith(
    ...tradesRequest('result-selection', { limit: 20, offset: 20 }),
  );
  expect(await screen.findByText('Showing 21–40 of 45 trades')).toBeInTheDocument();
});

it('switches stocks and trades to the test period', async () => {
  await renderResult();

  await userEvent.click(screen.getByRole('button', { name: 'Test period' }));

  await waitFor(() =>
    expect(mockedGet).toHaveBeenLastCalledWith(
      ...tradesRequest('result-test', { limit: 20, offset: 0 }),
    ),
  );
  expect(screen.queryByRole('button', { name: 'MSFT' })).not.toBeInTheDocument();
});
