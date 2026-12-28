import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { WatchlistUpdatePage } from './WatchlistUpdatePage';
import { apiClient } from '../../api/client';
import type { WatchlistUpdate } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

const UPDATE: WatchlistUpdate = {
  id: 5,
  started_at: '2026-12-28T15:30:00Z',
  finished_at: '2026-12-28T15:30:42Z',
  status: 'succeeded',
  target_size: 14,
  added: [
    { ticker: 'NEW', name: 'New Corp', reason: 'Fast growth.' },
    { ticker: 'NEXT', name: 'Next Corp', reason: 'New market.' },
  ],
  removed: [{ ticker: 'OLD', name: 'Old Corp', reason: 'Growth has stalled.' }],
  error: null,
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/runs/watchlist/5']}>
        <Routes>
          <Route path="runs/watchlist/:updateId" element={<WatchlistUpdatePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('WatchlistUpdatePage', () => {
  it('shows the time, duration and target size of the update in its address', async () => {
    mockedGet.mockResolvedValue({ data: UPDATE });
    renderPage();

    expect(
      await screen.findByText(new Date(UPDATE.started_at).toLocaleString()),
    ).toBeInTheDocument();
    expect(screen.getByText('succeeded')).toBeInTheDocument();
    expect(screen.getByText('42000 ms')).toBeInTheDocument();
    expect(screen.getByText('14 stocks')).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/watchlist/updates/5');
  });

  it('shows every added and removed stock with its reason', async () => {
    mockedGet.mockResolvedValue({ data: UPDATE });
    renderPage();

    const stocks = await screen.findAllByRole('listitem');
    expect(stocks.map((stock) => stock.textContent)).toEqual([
      'NEW New CorpFast growth.',
      'NEXT Next CorpNew market.',
      'OLD Old CorpGrowth has stalled.',
    ]);
  });

  it('says when nothing changed', async () => {
    mockedGet.mockResolvedValue({ data: { ...UPDATE, added: [], removed: [] } });
    renderPage();

    expect(await screen.findByText('No stock was added or removed.')).toBeInTheDocument();
  });

  it('shows why an update failed and what it had already added', async () => {
    mockedGet.mockResolvedValue({
      data: { ...UPDATE, status: 'failed', removed: [], error: 'The AI did not answer.' },
    });
    renderPage();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The update failed.');
    expect(alert).toHaveTextContent('The AI did not answer.');
    expect(screen.getByText('Fast growth.')).toBeInTheDocument();
  });

  it('says that an update is running', async () => {
    mockedGet.mockResolvedValue({
      data: { ...UPDATE, status: 'running', finished_at: null, added: [], removed: [] },
    });
    renderPage();

    expect(await screen.findByText('The update is running.')).toBeInTheDocument();
    expect(screen.queryByText('No stock was added or removed.')).not.toBeInTheDocument();
  });

  it('says that an unknown update could not be loaded and links to the runs', async () => {
    mockedGet.mockRejectedValue(new Error('404'));
    renderPage();

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load the watchlist update',
    );
    expect(screen.getByRole('link', { name: 'runs list' })).toHaveAttribute('href', '/runs');
  });
});
