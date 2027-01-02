import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { UniverseUpdatePage } from './UniverseUpdatePage';
import { apiClient } from '../../api/client';
import type { UniverseUpdate } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

const UPDATE: UniverseUpdate = {
  id: 8,
  universe: 'sp500',
  started_at: '2026-12-28T15:10:00Z',
  finished_at: '2026-12-28T15:10:42Z',
  status: 'succeeded',
  target_stocks: 130,
  added: [{ ticker: 'LIN', name: 'Linde', reason: 'Fills the sector.' }],
  removed: [{ ticker: 'AES', name: 'AES Corp', reason: 'Not in the S&P 500.' }],
  moved: [{ ticker: 'HOOD', name: 'Robinhood', reason: 'Joined the S&P 500.' }],
  error: null,
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/runs/universe/8']}>
        <Routes>
          <Route path="runs/universe/:updateId" element={<UniverseUpdatePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('UniverseUpdatePage', () => {
  it('shows the duration and target size of the update in its address', async () => {
    mockedGet.mockResolvedValue({ data: UPDATE });
    renderPage();

    expect(await screen.findByText('130 stocks')).toBeInTheDocument();
    expect(screen.getByText('42000 ms')).toBeInTheDocument();
    expect(screen.getByText('succeeded')).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/universe/updates/8');
  });

  it('shows every added, removed and moved stock with its reason', async () => {
    mockedGet.mockResolvedValue({ data: UPDATE });
    renderPage();

    const stocks = await screen.findAllByRole('listitem');
    expect(stocks.map((stock) => stock.textContent)).toEqual([
      'LIN LindeFills the sector.',
      'AES AES CorpNot in the S&P 500.',
      'HOOD RobinhoodJoined the S&P 500.',
    ]);
    expect(screen.getByText('Moved from the watchlist')).toBeInTheDocument();
  });

  it.each([
    { universe: 'sp500', title: 'Universe update: S&P 500' },
    { universe: 'sp_midcap_400', title: 'Universe update: S&P MidCap 400' },
    { universe: 'sp_smallcap_600', title: 'Universe update: S&P SmallCap 600' },
  ])('is titled "$title"', async ({ universe, title }) => {
    mockedGet.mockResolvedValue({ data: { ...UPDATE, universe } });
    renderPage();

    expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument();
  });

  it('says when nothing changed', async () => {
    mockedGet.mockResolvedValue({ data: { ...UPDATE, added: [], removed: [], moved: [] } });
    renderPage();

    expect(
      await screen.findByText('No stock was added, removed or moved.'),
    ).toBeInTheDocument();
  });

  it('shows why an update failed', async () => {
    mockedGet.mockResolvedValue({
      data: {
        ...UPDATE,
        status: 'failed',
        added: [],
        removed: [],
        moved: [],
        error: 'The index list is too old.',
      },
    });
    renderPage();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The update failed.');
    expect(alert).toHaveTextContent('The index list is too old.');
  });

  it('says that an unknown update could not be loaded and links to the runs', async () => {
    mockedGet.mockRejectedValue(new Error('404'));
    renderPage();

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load the universe update',
    );
    expect(screen.getByRole('link', { name: 'runs list' })).toHaveAttribute('href', '/runs');
  });
});
