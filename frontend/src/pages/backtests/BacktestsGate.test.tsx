import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { App } from '../../App';
import { apiClient } from '../../api/client';

vi.mock('../../api/client', () => ({ apiClient: { get: vi.fn() } }));

const mockedGet = vi.mocked(apiClient.get);

function openBacktests(environment: Promise<unknown>) {
  mockedGet.mockImplementation((url: string) =>
    url.endsWith('/system/environment')
      ? environment
      : Promise.resolve({ data: { items: [], total: 0 } }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/backtests']}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function backtestRequests() {
  return mockedGet.mock.calls.filter(([url]) => url.includes('/backtests'));
}

beforeEach(() => {
  vi.clearAllMocks();
});

it('opens the backtest list where backtests are enabled', async () => {
  openBacktests(Promise.resolve({ data: { backtests_enabled: true } }));

  expect(await screen.findByText(/No backtests yet/)).toBeInTheDocument();
});

it.each([
  ['disabled', Promise.resolve({ data: { backtests_enabled: false } })],
  ['unknown', new Promise(() => {})],
])('says backtests are not available while the status is %s', async (_name, environment) => {
  openBacktests(environment);

  expect(await screen.findByText('Backtests are not available here.')).toBeInTheDocument();
  expect(backtestRequests()).toHaveLength(0);
});
