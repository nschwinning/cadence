import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { AxiosError, AxiosHeaders } from 'axios';
import type { AxiosRequestConfig } from 'axios';
import { AssetsPage } from './AssetsPage';
import { apiClient } from '../../api/client';
import {
  CRYPTO,
  EMPTY_CRYPTO,
  EMPTY_MIDCAP,
  EMPTY_SMALLCAP,
  listEntry,
  MIDCAP,
  SMALLCAP,
  SP500,
  UNIVERSES_URL,
} from '../../lib/universeFixtures';
import type {
  Asset,
  AssetPage,
  DashboardMetrics,
  Universe,
  UniverseState,
} from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedDelete = vi.mocked(apiClient.delete);

/** Minimal IntersectionObserver stub so the infinite-scroll effect is inert. */
class NoopIntersectionObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
  takeRecords(): IntersectionObserverEntry[] {
    return [];
  }
}

function page(items: Asset[], total = items.length): { data: AssetPage } {
  return { data: { items, total } };
}

const UNIVERSE_OFF: UniverseState = {
  universe: 'sp500',
  baseline_index: 'S&P 500',
  target_stocks: null,
  current_stocks: 1,
  last_update: null,
};

function routeAssets(assets: { data: AssetPage }, universes: readonly Universe[] = [SP500, MIDCAP, SMALLCAP, CRYPTO]) {
  mockedGet.mockImplementation((url: string) => {
    if (url === UNIVERSES_URL) return Promise.resolve({ data: universes });
    return Promise.resolve(url === '/api/v1/universe/update' ? { data: UNIVERSE_OFF } : assets);
  });
}

const apple: Asset = {
  id: 1,
  ticker: 'AAPL',
  name: 'Apple Inc.',
  alpaca_symbol: 'AAPL',
  category: 'stock',
  sector: 'technology',
  exchange: 'NASDAQ',
  currency: 'USD',
  market_cap_usd: 2_500_000_000_000,
  avg_daily_turnover_usd: 8_000_000_000,
  history_years: 20,
  lists: [listEntry('sp500')],
  is_eligible: true,
  criteria_results: [],
  created_at: '2026-08-01T00:00:00Z',
  fundamentals: null,
};

const bitcoin: Asset = {
  ...apple,
  id: 2,
  ticker: 'BTCUSD',
  name: 'Bitcoin',
  category: 'crypto',
  sector: null,
  lists: [listEntry('crypto')],
};

function renderWithClient(ui: ReactNode, address = '/assets') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[address]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('AssetsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    vi.stubGlobal('IntersectionObserver', NoopIntersectionObserver);
    routeAssets(page([apple]));
  });

  it('renders an asset row linking to its detail page and a total from the envelope', async () => {
    routeAssets(page([apple], 7));

    renderWithClient(<AssetsPage />);

    const row = (await screen.findByText('Apple Inc.')).closest('tr');
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getByText('Eligible')).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'AAPL' })).toHaveAttribute(
      'href',
      '/assets/AAPL',
    );
    expect(screen.getByText('Showing 1 of 7')).toBeInTheDocument();
  });

  it('marks pinned stocks and stocks being removed', async () => {
    const pinned = { ...apple, id: 3, ticker: 'ASML', name: 'ASML Holding', lists: [listEntry('sp500', { is_pinned: true })] };
    const leaving = {
      ...apple,
      id: 4,
      ticker: 'AES',
      name: 'AES Corp',
      lists: [listEntry('sp500', { removal_requested_at: '2026-12-28T15:10:00Z' })],
    };
    routeAssets(page([apple, pinned, leaving]));

    renderWithClient(<AssetsPage />);

    const row = (name: string) => screen.getByRole('row', { name: new RegExp(name) });
    await screen.findByText('ASML Holding');
    expect(within(row('ASML Holding')).getByText('Pinned')).toBeInTheDocument();
    expect(within(row('AES Corp')).getByText('Being removed')).toBeInTheDocument();
    expect(within(row('Apple Inc.')).queryByText(/Pinned|Being removed/)).not.toBeInTheDocument();
  });

  it('shows the monthly update with its baseline index', async () => {
    renderWithClient(<AssetsPage />);

    expect(await screen.findByRole('heading', { name: 'Monthly update' })).toBeInTheDocument();
    expect(await screen.findByText(/Baseline index:/)).toHaveTextContent('Baseline index: S&P 500');
  });

  it('labels failed criteria from each asset\'s own thresholds (crypto vs stock)', async () => {
    const ineligibleStock: Asset = {
      ...apple,
      id: 10,
      ticker: 'TINY',
      name: 'Tiny Stock',
      is_eligible: false,
      criteria_results: [
        { name: 'market_cap', passed: false, value: 5, threshold: 1_000_000_000 },
        { name: 'history', passed: false, value: 2, threshold: 5 },
      ],
    };
    const ineligibleCrypto: Asset = {
      ...bitcoin,
      id: 11,
      ticker: 'NEWCOIN',
      name: 'New Coin',
      is_eligible: false,
      criteria_results: [
        { name: 'market_cap', passed: false, value: 5, threshold: 2_000_000_000 },
        { name: 'avg_daily_turnover', passed: false, value: 5, threshold: 10_000_000 },
        { name: 'history', passed: false, value: 0.5, threshold: 1 },
      ],
    };
    routeAssets(page([ineligibleStock, ineligibleCrypto]));

    renderWithClient(<AssetsPage />);

    const stockRow = (await screen.findByText('Tiny Stock')).closest('tr');
    expect(
      within(stockRow as HTMLElement).getByText('Not eligible'),
    ).toHaveAttribute('title', 'Failed: Market cap > $1.0B, History ≥ 5 years');

    const cryptoRow = screen.getByText('New Coin').closest('tr');
    expect(
      within(cryptoRow as HTMLElement).getByText('Not eligible'),
    ).toHaveAttribute(
      'title',
      'Failed: Market cap > $2.0B, Avg daily turnover ≥ $10.0M, History ≥ 1 year',
    );
  });

  it('flags an asset with no Alpaca symbol as not tradable, and leaves tradable assets unflagged', async () => {
    const foreign: Asset = {
      ...apple,
      id: 20,
      ticker: 'ASML.AS',
      name: 'ASML Amsterdam',
      alpaca_symbol: null,
    };
    routeAssets(page([apple, foreign]));

    renderWithClient(<AssetsPage />);

    const foreignRow = (await screen.findByText('ASML Amsterdam')).closest('tr');
    expect(foreignRow).not.toBeNull();
    expect(
      within(foreignRow as HTMLElement).getByText('Not on Alpaca'),
    ).toBeInTheDocument();

    const tradableRow = screen.getByText('Apple Inc.').closest('tr');
    expect(
      within(tradableRow as HTMLElement).queryByText('Not on Alpaca'),
    ).not.toBeInTheDocument();
  });

  it('surfaces a specific message when adding a duplicate ticker (409)', async () => {
    const user = userEvent.setup();
    mockedPost.mockRejectedValue({
      isAxiosError: true,
      response: { status: 409 },
    });
    // Make axios.isAxiosError recognize our shape.
    const axios = await import('axios');
    vi.spyOn(axios.default, 'isAxiosError').mockReturnValue(true);

    renderWithClient(<AssetsPage />);
    await screen.findByText('Apple Inc.');

    await user.type(screen.getByLabelText('Ticker symbol'), 'AAPL');
    await user.click(screen.getByRole('button', { name: 'Add' }));

    expect(
      await screen.findByText('That asset already exists in the S&P 500 universe.'),
    ).toBeInTheDocument();
  });

  describe('sector chart', () => {
    function routeSectors(by_sector: DashboardMetrics['assets']['by_sector']) {
      const metrics: DashboardMetrics = {
        assets: {
          total: 40,
          eligible: 30,
          ineligible: 10,
          by_category: [{ key: 'stock', count: 40 }],
          by_sector,
        },
        portfolio_count: 0,
        paper_trading: { active_sessions: 0, recent_trades: 0 },
      };
      mockedGet.mockImplementation((url: string) => {
        if (url === '/api/v1/dashboard/metrics') return Promise.resolve({ data: metrics });
        if (url === UNIVERSES_URL) return Promise.resolve({ data: [SP500, MIDCAP, SMALLCAP, CRYPTO] });
        if (url === '/api/v1/universe/update') return Promise.resolve({ data: UNIVERSE_OFF });
        return Promise.resolve(page([apple]));
      });
    }
    const SECTORS = [
      { key: 'technology', count: 30 },
      { key: 'energy', count: 10 },
    ];

    it('shows a stock universe by sector with the total in the center', async () => {
      routeSectors(SECTORS);
      renderWithClient(<AssetsPage />);

      const chart = within(await screen.findByRole('region', { name: 'By sector' }));
      expect(chart.getByText('40')).toBeInTheDocument();
      expect(screen.queryByText('By category')).not.toBeInTheDocument();
    });

    it('shows the number and share of a sector on hover', async () => {
      routeSectors(SECTORS);
      renderWithClient(<AssetsPage />);

      const chart = within(await screen.findByRole('region', { name: 'By sector' }));
      await userEvent.hover(chart.getByRole('button', { name: /^Technology/ }));

      expect(chart.getByText('Technology')).toBeInTheDocument();
      expect(chart.getByText('30')).toBeInTheDocument();
      expect(chart.getByText('75.0%')).toBeInTheDocument();
    });

    it('says that there is no data when no stock has a sector', async () => {
      routeSectors([{ key: 'no sector', count: 40 }]);
      renderWithClient(<AssetsPage />);

      const chart = within(await screen.findByRole('region', { name: 'By sector' }));
      expect(chart.getByText('No data yet')).toBeInTheDocument();
      expect(chart.queryByRole('button')).not.toBeInTheDocument();
    });

    it('is not shown for Crypto', async () => {
      routeSectors([{ key: 'no sector', count: 4 }]);
      renderWithClient(<AssetsPage />, '/assets?universe=crypto');

      await screen.findByText('Apple Inc.');
      expect(screen.queryByRole('region', { name: 'By sector' })).not.toBeInTheDocument();
    });
  });

  describe('with several universes', () => {
    /** The `universe` or `list` each request for a section carries, by address. */
    function requestedUniverses(url: string): unknown[] {
      return mockedGet.mock.calls
        .filter(([requested]) => requested === url)
        .map(([, config]: [string, AxiosRequestConfig?]) => {
          return config?.params?.universe ?? config?.params?.list;
        });
    }

    it('links each universe with its index and number of stocks', async () => {
      renderWithClient(<AssetsPage />);

      const links = within(await screen.findByRole('navigation', { name: 'Universe' }));
      expect(await links.findByRole('link', { name: /^S&P 500.*131 stocks/ })).toHaveAttribute(
        'aria-current',
        'page',
      );
      const midcap = links.getByRole('link', { name: /^S&P MidCap 400.*55 stocks/ });
      expect(midcap).not.toHaveAttribute('aria-current');
      expect(midcap).toHaveAttribute('href', '/assets?universe=sp_midcap_400');
      expect(links.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
        '/assets',
        '/assets?universe=sp_midcap_400',
        '/assets?universe=sp_smallcap_600',
        '/assets?universe=crypto',
      ]);
    });

    it('loads every section for the universe chosen with the switch', async () => {
      renderWithClient(<AssetsPage />);
      await screen.findByText('Apple Inc.');
      mockedGet.mockClear();

      await userEvent.click(await screen.findByRole('link', { name: /^S&P MidCap 400/ }));

      expect(
        await screen.findByRole('heading', { name: 'S&P MidCap 400 universe' }),
      ).toBeInTheDocument();
      await screen.findByText('Apple Inc.');
      for (const url of [
        '/api/v1/universe/update',
        '/api/v1/dashboard/metrics',
      ]) {
        expect(new Set(requestedUniverses(url))).toEqual(new Set(['sp_midcap_400']));
      }
      expect(requestedUniverses('/api/v1/assets')).toEqual([['sp_midcap_400']]);
    });

    it.each([MIDCAP, SMALLCAP])('shows $name when the address names it', async ({ key, name }) => {
      renderWithClient(<AssetsPage />, `/assets?universe=${key}`);

      expect(
        await screen.findByRole('heading', { name: `${name} universe` }),
      ).toBeInTheDocument();
      expect(await screen.findByRole('link', { name: new RegExp(`^${name}`) })).toHaveAttribute(
        'aria-current',
        'page',
      );
    });

    it('adds a ticker to the shown universe', async () => {
      mockedPost.mockResolvedValue({ data: apple });
      renderWithClient(<AssetsPage />, '/assets?universe=sp_midcap_400');

      await userEvent.type(await screen.findByLabelText('Ticker symbol'), 'WSM');
      await userEvent.click(screen.getByRole('button', { name: 'Add' }));

      expect(mockedPost).toHaveBeenCalledWith('/api/v1/assets', {
        ticker: 'WSM',
        universe: 'sp_midcap_400',
      });
    });

    it.each([EMPTY_MIDCAP, EMPTY_SMALLCAP])(
      'says that $name has no stocks and that a target fills it',
      async ({ key, name }) => {
        routeAssets(page([]), [SP500, EMPTY_MIDCAP, EMPTY_SMALLCAP, CRYPTO]);
        renderWithClient(<AssetsPage />, `/assets?universe=${key}`);

        expect(
          await screen.findByText(`The ${name} universe has no stocks yet. Setting a target`, {
            exact: false,
          }),
        ).toBeInTheDocument();
      },
    );

    it.each(['sp500', 'sp_midcap_400', 'sp_smallcap_600', 'crypto'])(
      'shows no category filter or column for %s',
      async (universe) => {
        renderWithClient(<AssetsPage />, `/assets?universe=${universe}`);

        await screen.findByText('Apple Inc.');
        expect(screen.queryByRole('button', { name: /Categories/ })).not.toBeInTheDocument();
        expect(screen.queryByRole('columnheader', { name: 'Category' })).not.toBeInTheDocument();
      },
    );
  });

  describe('with the Crypto universe', () => {
    beforeEach(() => {
      routeAssets(page([bitcoin]));
    });

    it('lists its assets and says that it has no index and no monthly update', async () => {
      renderWithClient(<AssetsPage />);

      await userEvent.click(await screen.findByRole('link', { name: /^Crypto.*No index · 4 assets/ }));

      expect(await screen.findByRole('heading', { name: 'Crypto universe' })).toBeInTheDocument();
      expect(await screen.findByText('Bitcoin')).toBeInTheDocument();
      expect(
        screen.getByText(/Crypto follows no index and has no monthly update/),
      ).toBeInTheDocument();
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/assets',
        expect.objectContaining({ params: expect.objectContaining({ list: ['crypto'] }) }),
      );
      expect(screen.queryByRole('heading', { name: 'Monthly update' })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Sectors/ })).not.toBeInTheDocument();
      expect(screen.queryByRole('columnheader', { name: 'Sector' })).not.toBeInTheDocument();
    });

    it('stays chosen after a reload', async () => {
      renderWithClient(<AssetsPage />, '/assets?universe=crypto');

      expect(await screen.findByRole('link', { name: /^Crypto/ })).toHaveAttribute(
        'aria-current',
        'page',
      );
    });

    it('adds a coin to the Crypto universe', async () => {
      mockedPost.mockResolvedValue({ data: bitcoin });
      renderWithClient(<AssetsPage />, '/assets?universe=crypto');

      await userEvent.type(await screen.findByLabelText('Ticker symbol'), 'ETH-USD');
      await userEvent.click(screen.getByRole('button', { name: 'Add' }));

      expect(mockedPost).toHaveBeenCalledWith('/api/v1/assets', {
        ticker: 'ETH-USD',
        universe: 'crypto',
      });
    });

    it('shows why a coin cannot be added to a stock universe', async () => {
      const reason = 'ETH-USD is crypto, and crypto belongs to the Crypto universe.';
      mockedPost.mockRejectedValue(
        new AxiosError('refused', undefined, undefined, undefined, {
          status: 422,
          statusText: '',
          headers: {},
          config: { headers: new AxiosHeaders() },
          data: { detail: reason },
        }),
      );
      renderWithClient(<AssetsPage />);

      await userEvent.type(await screen.findByLabelText('Ticker symbol'), 'ETH-USD');
      await userEvent.click(screen.getByRole('button', { name: 'Add' }));

      expect(await screen.findByText(reason)).toBeInTheDocument();
    });

    it('says how to fill it while it is empty', async () => {
      routeAssets(page([]), [SP500, MIDCAP, EMPTY_CRYPTO]);
      renderWithClient(<AssetsPage />, '/assets?universe=crypto');

      expect(
        await screen.findByText(
          'The Crypto universe has no assets yet. Add them or get them recommended below.',
        ),
      ).toBeInTheDocument();
    });

    it('says that a removed coin will be deleted and removes it from Crypto', async () => {
      mockedDelete.mockResolvedValue({ data: undefined });
      renderWithClient(<AssetsPage />, '/assets?universe=crypto');

      await userEvent.click(await screen.findByRole('button', { name: 'Delete BTCUSD' }));
      const group = screen.getByRole('group', { name: 'Delete BTCUSD' });
      expect(group).toHaveTextContent('Remove BTCUSD from the Crypto universe?');
      expect(group).toHaveTextContent('It is in no other list and will be deleted.');
      await userEvent.click(within(group).getByRole('button', { name: 'Remove' }));

      expect(mockedDelete).toHaveBeenCalledWith('/api/v1/assets/2', { params: { list: 'crypto' } });
    });
  });

  describe('removing an asset', () => {
    it.each<{ readonly asset: Asset; readonly consequence: string }>([
      { asset: apple, consequence: 'It is in no other list and will be deleted.' },
      {
        asset: { ...apple, lists: [listEntry('sp500'), listEntry('watchlist')] },
        consequence: 'It stays on the watchlist.',
      },
      {
        asset: { ...apple, lists: [listEntry('sp500'), listEntry('sp_midcap_400')] },
        consequence: 'It stays in the S&P MidCap 400 universe.',
      },
    ])('says "$consequence" and removes it from the shown universe', async (example) => {
      routeAssets(page([example.asset]));
      mockedDelete.mockResolvedValue({ data: undefined });
      renderWithClient(<AssetsPage />);

      const name = `Delete ${example.asset.ticker}`;
      await userEvent.click(await screen.findByRole('button', { name }));
      const group = screen.getByRole('group', { name });
      expect(group).toHaveTextContent(example.consequence);
      expect(mockedDelete).not.toHaveBeenCalled();
      await userEvent.click(within(group).getByRole('button', { name: 'Remove' }));

      expect(mockedDelete).toHaveBeenCalledWith(`/api/v1/assets/${example.asset.id}`, {
        params: { list: 'sp500' },
      });
    });

    it('removes nothing after "Cancel"', async () => {
      renderWithClient(<AssetsPage />);

      await userEvent.click(await screen.findByRole('button', { name: 'Delete AAPL' }));
      await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));

      expect(screen.getByRole('button', { name: 'Delete AAPL' })).toBeInTheDocument();
      expect(mockedDelete).not.toHaveBeenCalled();
    });
  });
});
