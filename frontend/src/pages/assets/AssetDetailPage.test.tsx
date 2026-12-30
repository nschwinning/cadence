import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import type { ReactNode } from 'react';
import { AssetDetailPage } from './AssetDetailPage';
import { apiClient } from '../../api/client';
import type { Role } from '../../auth/roles';
import { listEntry } from '../../lib/universeFixtures';
import type {
  AssetDetail,
  AssetFundamentals,
  AssetIndicatorResponse,
  AssetUniverse,
  WatchlistIndicator,
} from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), put: vi.fn() },
}));

const signedIn = vi.hoisted(() => ({ isAdmin: true }));

vi.mock('../../auth/useRoles', () => ({
  useHasRole: (role: Role) => role !== 'admin' || signedIn.isAdmin,
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPut = vi.mocked(apiClient.put);

const baseDetail: AssetDetail = {
  id: 1,
  ticker: 'AAPL',
  name: 'Apple Inc.',
  category: 'stock',
  sector: 'technology',
  exchange: 'NASDAQ',
  currency: 'USD',
  current_price: 190,
  previous_close: 180,
  short_description: 'Consumer electronics.',
  country: 'United States',
  city: 'Cupertino',
  employees: 160000,
  website: 'https://apple.com',
  volume: 50_000_000,
  avg_volume: 60_000_000,
  price_history: [
    { date: '2026-09-01', close: 180 },
    { date: '2026-09-02', close: 185 },
    { date: '2026-09-03', close: 190 },
  ],
  snapshot_date: '2026-09-03',
  lists: [listEntry('sp500')],
  fundamentals: null,
};

const fundamentals: AssetFundamentals = {
  source: 'sec-edgar',
  status: 'available',
  cik: '0000320193',
  document: {
    figures: { revenue: { value: 1_000_000_000, period_end: '2025-12-31' } },
    company_details: {},
  },
  fetched_at: '2026-10-15T00:00:00Z',
};

function indicator(
  overrides: Partial<WatchlistIndicator> = {},
): WatchlistIndicator {
  return {
    asset_id: 1,
    ticker: 'AAPL',
    trading_date: '2026-09-03',
    bar_count: 320,
    insufficient_history: false,
    rsi_14: 55.2,
    macd_line: 1.23,
    macd_signal: 1.1,
    macd_hist: 0.13,
    ema_20: 101.5,
    bb_pctb: 0.6,
    bb_width: 0.08,
    hvol_20: 0.25,
    vol_ratio_50: 1.4,
    obv_change_20d: 1_200_000,
    rev_macd_hist_rollover: false,
    rev_rsi_rollover: false,
    rev_return_decel: false,
    rev_obv_price_divergence: false,
    ...overrides,
  };
}

/**
 * Route the two GET calls the detail page makes: the detail read and the
 * per-asset technical read.
 */
function mockRoutes(
  detail: AssetDetail,
  indicatorResponse: AssetIndicatorResponse,
) {
  mockedGet.mockImplementation((url: string) => {
    if (url.includes('/technical-indicators/assets/')) {
      return Promise.resolve({ data: indicatorResponse });
    }
    return Promise.resolve({ data: detail });
  });
}

function renderAt(path: string, ui: ReactNode, state?: unknown) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[{ pathname: path, state }]}>
        <Routes>
          <Route path="/assets/:ticker" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('AssetDetailPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    signedIn.isAdmin = true;
  });

  it.each([
    {
      isPinned: false,
      button: 'Pin in the S&P 500 universe',
      nextButton: 'Unpin in the S&P 500 universe',
    },
    {
      isPinned: true,
      button: 'Unpin in the S&P 500 universe',
      nextButton: 'Pin in the S&P 500 universe',
    },
  ])('changes the pin of a universe stock with "$button"', async (example) => {
    const withPin = (isPinned: boolean): AssetDetail => ({
      ...baseDetail,
      lists: [listEntry('sp500', { is_pinned: isPinned })],
    });
    let detail = withPin(example.isPinned);
    mockedGet.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.includes('/technical-indicators/') ? { min_bars: 250, indicator: null } : detail,
      }),
    );
    mockedPut.mockImplementation(() => {
      detail = withPin(!example.isPinned);
      return Promise.resolve({ data: detail });
    });
    renderAt('/assets/AAPL', <AssetDetailPage />);

    await userEvent.click(await screen.findByRole('button', { name: example.button }));

    expect(await screen.findByRole('button', { name: example.nextButton })).toBeInTheDocument();
    expect(mockedPut).toHaveBeenCalledWith('/api/v1/assets/1/pin', {
      universe: 'sp500',
      is_pinned: !example.isPinned,
    });
  });

  it('says so when the pin could not be changed', async () => {
    mockRoutes(baseDetail, { min_bars: 250, indicator: null });
    mockedPut.mockRejectedValue(new Error('boom'));
    renderAt('/assets/AAPL', <AssetDetailPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^Pin/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not change the pin.');
  });

  it.each<{ readonly reason: string; readonly detail: Partial<AssetDetail> }>([
    { reason: 'crypto', detail: { category: 'crypto', lists: [] } },
    { reason: 'a watchlist stock', detail: { lists: [listEntry('watchlist')] } },
    {
      reason: 'a stock being removed',
      detail: { lists: [listEntry('sp500', { removal_requested_at: '2026-12-28T15:10:00Z' })] },
    },
  ])('offers no pin for $reason', async ({ detail }) => {
    mockRoutes({ ...baseDetail, ...detail }, { min_bars: 250, indicator: null });
    renderAt('/assets/AAPL', <AssetDetailPage />);

    await screen.findByRole('heading', { name: 'Apple Inc.' });

    expect(screen.queryByRole('button', { name: /^Pin/ })).not.toBeInTheDocument();
  });

  it('shows other users that a stock is pinned without a way to change it', async () => {
    signedIn.isAdmin = false;
    mockRoutes({ ...baseDetail, lists: [listEntry('sp500', { is_pinned: true })] }, { min_bars: 250, indicator: null });
    renderAt('/assets/AAPL', <AssetDetailPage />);

    expect(await screen.findByText('Pinned')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Unpin/ })).not.toBeInTheDocument();
  });

  it('marks a stock being removed', async () => {
    mockRoutes(
      {
        ...baseDetail,
        lists: [listEntry('sp500', { removal_requested_at: '2026-12-28T15:10:00Z' })],
      },
      { min_bars: 250, indicator: null },
    );
    renderAt('/assets/AAPL', <AssetDetailPage />);

    expect(await screen.findByText('Being removed')).toBeInTheDocument();
  });

  it('shows each list of a stock with a pin per universe', async () => {
    mockRoutes(
      {
        ...baseDetail,
        lists: [
          listEntry('sp500'),
          listEntry('sp_midcap_400', { is_pinned: true }),
          listEntry('watchlist'),
        ],
      },
      { min_bars: 250, indicator: null },
    );
    mockedPut.mockResolvedValue({ data: baseDetail });
    renderAt('/assets/AAPL', <AssetDetailPage />);

    const lists = within(await screen.findByRole('region', { name: 'Lists' }));
    for (const name of ['S&P 500 universe', 'S&P MidCap 400 universe', 'Watchlist']) {
      expect(lists.getByText(name)).toBeInTheDocument();
    }
    expect(lists.getAllByRole('button')).toHaveLength(2);
    await userEvent.click(
      lists.getByRole('button', { name: 'Unpin in the S&P MidCap 400 universe' }),
    );

    expect(mockedPut).toHaveBeenCalledWith('/api/v1/assets/1/pin', {
      universe: 'sp_midcap_400',
      is_pinned: false,
    });
  });

  it('names the Crypto universe as the only list of a crypto asset and offers no pin', async () => {
    mockRoutes(
      { ...baseDetail, category: 'crypto', lists: [listEntry('crypto')] },
      { min_bars: 250, indicator: null },
    );
    renderAt('/assets/AAPL', <AssetDetailPage />);

    const lists = within(await screen.findByRole('region', { name: 'Lists' }));
    expect(lists.getAllByRole('listitem')).toHaveLength(1);
    expect(lists.getByText('Crypto universe')).toBeInTheDocument();
    expect(lists.queryByRole('button')).not.toBeInTheDocument();
  });

  it('renders the asset name, price, and company facts', async () => {
    mockRoutes(baseDetail, { min_bars: 250, indicator: indicator() });

    renderAt('/assets/AAPL', <AssetDetailPage />);

    expect(
      await screen.findByRole('heading', { name: 'Apple Inc.' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Consumer electronics.')).toBeInTheDocument();
    expect(screen.getByText('Cupertino')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'https://apple.com' }),
    ).toBeInTheDocument();
  });

  it('shows fundamentals when present', async () => {
    mockRoutes(
      { ...baseDetail, fundamentals },
      { min_bars: 250, indicator: indicator() },
    );

    renderAt('/assets/AAPL', <AssetDetailPage />);

    expect(
      await screen.findByRole('heading', { name: 'Fundamentals' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Revenue')).toBeInTheDocument();
    expect(screen.getByText('$1.0B')).toBeInTheDocument();
  });

  it('shows an unavailable note when fundamentals are absent', async () => {
    mockRoutes(baseDetail, { min_bars: 250, indicator: indicator() });

    renderAt('/assets/AAPL', <AssetDetailPage />);

    expect(
      await screen.findByText('No fundamentals on record for this asset.'),
    ).toBeInTheDocument();
  });

  it('shows the technical profile at or above the bar floor', async () => {
    mockRoutes(baseDetail, { min_bars: 250, indicator: indicator() });

    renderAt('/assets/AAPL', <AssetDetailPage />);

    expect(await screen.findByText('RSI (14)')).toBeInTheDocument();
    expect(screen.getByText('55.2')).toBeInTheDocument();
  });

  it('shows the insufficient-history state below the bar floor', async () => {
    mockRoutes(baseDetail, {
      min_bars: 250,
      indicator: indicator({
        insufficient_history: true,
        bar_count: 40,
        rsi_14: null,
      }),
    });

    renderAt('/assets/AAPL', <AssetDetailPage />);

    expect(
      await screen.findByText(/Insufficient history for technical indicators/),
    ).toBeInTheDocument();
  });

  it('defaults the back link to the assets page when no origin is given', async () => {
    mockRoutes(baseDetail, { min_bars: 250, indicator: indicator() });

    renderAt('/assets/AAPL', <AssetDetailPage />);

    const back = await screen.findByRole('link', { name: /Back to assets/ });
    expect(back).toHaveAttribute('href', '/assets');
  });

  it.each<AssetUniverse>(['sp_midcap_400', 'crypto'])(
    'points the back link to the %s universe it was opened from',
    async (universe) => {
      mockRoutes(baseDetail, { min_bars: 250, indicator: indicator() });

      renderAt('/assets/AAPL', <AssetDetailPage />, { from: 'assets', universe });

      const back = await screen.findByRole('link', { name: /Back to assets/ });
      expect(back).toHaveAttribute('href', `/assets?universe=${universe}`);
    },
  );

  it('points the back link to the watchlist when navigated from it', async () => {
    mockRoutes(baseDetail, { min_bars: 250, indicator: indicator() });

    renderAt('/assets/AAPL', <AssetDetailPage />, { from: 'watchlist' });

    const back = await screen.findByRole('link', { name: /Back to watchlist/ });
    expect(back).toHaveAttribute('href', '/watchlist');
  });

  it('shows a not-found state on a 404', async () => {
    const axios = await import('axios');
    vi.spyOn(axios.default, 'isAxiosError').mockReturnValue(true);
    mockedGet.mockRejectedValue({
      isAxiosError: true,
      response: { status: 404 },
    });

    renderAt('/assets/NOPE', <AssetDetailPage />);

    expect(
      await screen.findByRole('heading', { name: 'Asset not found' }),
    ).toBeInTheDocument();
  });
});
