import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError, AxiosHeaders } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { WatchlistPage } from './WatchlistPage';
import { apiClient } from '../../api/client';
import { listEntry } from '../../lib/universeFixtures';
import type {
  Asset,
  ModelCatalogEntry,
  RecommendationRun,
  WatchlistState,
} from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedPut = vi.mocked(apiClient.put);

const WATCHLIST_STATE: WatchlistState = {
  target_percent: null,
  target_size: null,
  current_size: 1,
  universe_size: 135,
  last_update: null,
};

const WITH_TARGET: WatchlistState = { ...WATCHLIST_STATE, target_percent: 10, target_size: 14 };

const DISCOVERY_DISABLED =
  'The weekly update fills the watchlist. Turn it off to discover companies yourself.';

function makeAsset(overrides: Partial<Asset> = {}): Asset {
  return {
    id: 1,
    ticker: 'EMERG',
    name: 'Example Corp',
    alpaca_symbol: 'EMERG',
    category: 'stock',
    sector: 'technology',
    exchange: 'NASDAQ',
    currency: 'USD',
    lists: [listEntry('watchlist')],
    market_cap_usd: 1_000_000_000,
    avg_daily_turnover_usd: 1_000_000,
    history_years: 2,
    is_eligible: false,
    criteria_results: [],
    created_at: '2026-10-05T00:00:00Z',
    fundamentals: null,
    ...overrides,
  };
}

function makeRun(overrides: Partial<RecommendationRun> = {}): RecommendationRun {
  return {
    id: 7,
    created_at: '2026-10-05T00:00:00Z',
    status: 'completed',
    requested_count: 3,
    requested_categories: ['stock'],
    prompt: 'p',
    tool_call_count: 1,
    results: [{ ticker: 'EMERG', outcome: 'added', detail: null }],
    error: null,
    target: 'watchlist',
    model: 'gpt-5-mini',
    ...overrides,
  };
}

/**
 * Route `apiClient.get` by URL: the watchlist is listed via the shared assets
 * endpoint; recommendation-run polling hits a separate endpoint.
 */
function routeGet(
  assets: Asset[],
  { state = WATCHLIST_STATE, run = makeRun() }: { state?: WatchlistState; run?: RecommendationRun } = {},
) {
  mockedGet.mockImplementation((url: string) => {
    if (url.startsWith('/api/v1/recommendations')) {
      return Promise.resolve({ data: run });
    }
    if (url === '/api/v1/watchlist/update') {
      return Promise.resolve({ data: state });
    }
    return Promise.resolve({
      data: { items: assets, total: assets.length },
    });
  });
}

function renderPage(ui: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('WatchlistPage', () => {
  it('lists watchlist rows fetched for the watchlist and links to detail', async () => {
    routeGet([makeAsset()]);

    renderPage(<WatchlistPage />);

    const link = await screen.findByRole('link', { name: 'EMERG' });
    // Rows link to the shared asset detail page.
    expect(link).toHaveAttribute('href', '/assets/EMERG');
    expect(screen.getByText('Example Corp')).toBeInTheDocument();
    // An ineligible watchlist member is flagged, not hidden.
    expect(screen.getByText(/Below universe bar/)).toBeInTheDocument();

    // The list is fetched via the shared assets path, filtered to watchlist
    // members, with an allowed page size.
    expect(mockedGet).toHaveBeenCalledWith(
      '/api/v1/assets',
      expect.objectContaining({
        params: expect.objectContaining({
          list: ['watchlist'],
          limit: 20,
        }),
      }),
    );
  });

  it('does not render fundamentals or technical values inline', async () => {
    routeGet([makeAsset()]);

    renderPage(<WatchlistPage />);

    await screen.findByRole('link', { name: 'EMERG' });
    // The table is a jump-off point: no inline fundamentals / technicals.
    expect(screen.queryByText('Revenue')).not.toBeInTheDocument();
    expect(screen.queryByText('RSI (14)')).not.toBeInTheDocument();
    // The per-asset technical endpoint is never hit from the list page.
    expect(mockedGet).not.toHaveBeenCalledWith(
      expect.stringContaining('/technical-indicators'),
    );
  });

  it('exposes search, sort, and filter controls wired to the query', async () => {
    routeGet([makeAsset()]);

    renderPage(<WatchlistPage />);

    await screen.findByRole('link', { name: 'EMERG' });

    // Filter dropdowns are present.
    expect(
      screen.getByRole('button', { name: /categories/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /sectors/i })).toBeInTheDocument();

    // Sorting by name re-queries with the new sort field.
    await userEvent.click(screen.getByRole('button', { name: /name/i }));
    await waitFor(() => {
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/assets',
        expect.objectContaining({
          params: expect.objectContaining({ sort: 'name' }),
        }),
      );
    });

    // Searching re-queries with the (debounced) search term.
    await userEvent.type(screen.getByLabelText('Search watchlist'), 'emer');
    await waitFor(() => {
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/assets',
        expect.objectContaining({
          params: expect.objectContaining({ search: 'emer' }),
        }),
      );
    });
  });

  it('says who trades watchlist assets', async () => {
    routeGet([]);

    renderPage(<WatchlistPage />);

    expect(
      await screen.findByText(/Only portfolios that include watchlist assets trade them/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/never traded/)).not.toBeInTheDocument();
  });

  it('marks only the stocks that are being removed', async () => {
    routeGet([
      makeAsset({
        lists: [listEntry('watchlist', { removal_requested_at: '2026-12-28T15:30:00Z' })],
      }),
      makeAsset({ id: 2, ticker: 'STAYS', alpaca_symbol: 'STAYS' }),
    ]);

    renderPage(<WatchlistPage />);

    const removed = (await screen.findByRole('link', { name: 'EMERG' })).closest('tr');
    const staying = screen.getByRole('link', { name: 'STAYS' }).closest('tr');
    expect(removed).toHaveTextContent('Being removed');
    expect(staying).not.toHaveTextContent('Being removed');
  });

  it('marks a stock that is also in a universe with that universe', async () => {
    routeGet([
      makeAsset({ lists: [listEntry('sp_midcap_400'), listEntry('watchlist')] }),
      makeAsset({ id: 2, ticker: 'ONLY', alpaca_symbol: 'ONLY' }),
    ]);

    renderPage(<WatchlistPage />);

    const both = (await screen.findByRole('link', { name: 'EMERG' })).closest('tr');
    expect(both).toHaveTextContent('S&P MidCap 400');
    expect(screen.getByRole('link', { name: 'ONLY' }).closest('tr')).not.toHaveTextContent('S&P');
  });

  it('does not mark a watchlist stock that only leaves a universe as being removed', async () => {
    routeGet([
      makeAsset({
        lists: [
          listEntry('sp_midcap_400', { removal_requested_at: '2026-12-28T15:30:00Z' }),
          listEntry('watchlist'),
        ],
      }),
    ]);

    renderPage(<WatchlistPage />);

    const row = (await screen.findByRole('link', { name: 'EMERG' })).closest('tr');
    expect(row).not.toHaveTextContent('Being removed');
  });

  it.each([
    { name: 'without a target', state: WATCHLIST_STATE },
    { name: 'with a target', state: WITH_TARGET },
  ])('names the S&P 500 as the reference index $name', async ({ state }) => {
    routeGet([], { state });

    renderPage(<WatchlistPage />);

    expect(await screen.findByText('Reference index: S&P 500')).toBeInTheDocument();
    expect(
      screen.getByText(/a percentage of the S&P 500 universe, and a stock leaves it when it joins/),
    ).toBeInTheDocument();
  });

  it('shows the empty state when the watchlist has no members', async () => {
    routeGet([]);

    renderPage(<WatchlistPage />);

    expect(
      await screen.findByText(/Your watchlist is empty/),
    ).toBeInTheDocument();
  });

  it('surfaces an error when the watchlist cannot be loaded', async () => {
    mockedGet.mockRejectedValue(new Error('boom'));

    renderPage(<WatchlistPage />);

    expect(
      await screen.findByText(/Could not load the watchlist/),
    ).toBeInTheDocument();
  });

  it('triggers a watchlist-targeted recommendation run', async () => {
    mockedGet.mockImplementation((url: string) => {
      if (url.startsWith('/api/v1/recommendations')) {
        return Promise.resolve({ data: makeRun() });
      }
      if (url === '/api/v1/watchlist/update') {
        return Promise.resolve({ data: WATCHLIST_STATE });
      }
      return Promise.resolve({ data: { items: [], total: 0 } });
    });
    mockedPost.mockResolvedValue({ data: makeRun({ status: 'queued' }) });

    renderPage(<WatchlistPage />);

    await screen.findByText(/Your watchlist is empty/);

    await userEvent.click(screen.getByRole('button', { name: /discover/i }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({
        count: 3,
        categories: ['stock'],
        target: 'watchlist',
      }),
    );

    // The completed run's summary surfaces the added company.
    expect(
      await screen.findByText(/Added 1 company to your watchlist/),
    ).toBeInTheDocument();
  });

  it.each([
    { configured: 'claude-opus-5-5', shown: 'claude-opus-5-5' },
    { configured: 'gpt-5-mini', shown: 'gpt-5.6-luna' },
  ])('shows and sends $shown when Admin is set to $configured', async ({ configured, shown }) => {
    const models: ModelCatalogEntry[] = [
      { id: 'gpt-5-mini', name: 'GPT-5 Mini', retired: true },
      { id: 'gpt-5.6-luna', name: 'GPT-5.6 Luna', retired: false },
      { id: 'claude-opus-5-5', name: 'Claude Opus 5.5', retired: false },
    ];
    routeGet([]);
    const routeOthers = mockedGet.getMockImplementation();
    mockedGet.mockImplementation((url: string) => {
      if (url.endsWith('/paper-trading/models')) return Promise.resolve({ data: models });
      if (url === '/api/v1/admin/settings') {
        return Promise.resolve({ data: { recommender_model: configured, models } });
      }
      return routeOthers?.(url) ?? Promise.resolve({ data: null });
    });
    mockedPost.mockResolvedValue({ data: makeRun({ status: 'queued' }) });
    renderPage(<WatchlistPage />);

    await waitFor(() => expect(screen.getByLabelText('AI model')).toHaveValue(shown));
    await userEvent.click(screen.getByRole('button', { name: 'Discover' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ target: 'watchlist', model: shown }),
    );
  });

  it('disables the discovery and says why while a target is set', async () => {
    routeGet([makeAsset()], { state: WITH_TARGET });

    renderPage(<WatchlistPage />);

    expect(await screen.findByText(DISCOVERY_DISABLED)).toBeInTheDocument();
    expect(screen.getByLabelText(/How many to add/)).toBeDisabled();
    expect(screen.getByLabelText('AI model')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Discover' })).toBeDisabled();
  });

  it('keeps the discovery usable without a target', async () => {
    routeGet([makeAsset()]);

    renderPage(<WatchlistPage />);

    await screen.findByText(/The weekly update is off\./);
    expect(screen.getByRole('button', { name: 'Discover' })).toBeEnabled();
    expect(screen.queryByText(DISCOVERY_DISABLED)).not.toBeInTheDocument();
  });

  it('disables the discovery as soon as a target is saved', async () => {
    routeGet([makeAsset()]);
    mockedPut.mockResolvedValue({ data: WITH_TARGET });

    renderPage(<WatchlistPage />);
    await userEvent.type(await screen.findByLabelText('Target size in % of the S&P 500 universe'), '10');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText(DISCOVERY_DISABLED)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Discover' })).toBeDisabled();
  });

  it('enables the discovery as soon as the target is turned off', async () => {
    routeGet([makeAsset()], { state: WITH_TARGET });
    mockedPut.mockResolvedValue({ data: WATCHLIST_STATE });

    renderPage(<WatchlistPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));

    await waitFor(() => expect(screen.getByRole('button', { name: 'Discover' })).toBeEnabled());
    expect(screen.queryByText(DISCOVERY_DISABLED)).not.toBeInTheDocument();
  });

  it('keeps showing a run in progress after a target is saved', async () => {
    routeGet([makeAsset()], { run: makeRun({ status: 'searching', results: [] }) });
    mockedPost.mockResolvedValue({ data: makeRun({ status: 'queued', results: [] }) });
    mockedPut.mockResolvedValue({ data: WITH_TARGET });

    renderPage(<WatchlistPage />);
    await userEvent.type(await screen.findByLabelText('Target size in % of the S&P 500 universe'), '10');
    await userEvent.click(screen.getByRole('button', { name: 'Discover' }));
    await screen.findByText(/Discovering…/);
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    await screen.findByText(DISCOVERY_DISABLED);
    expect(screen.getByText(/Discovering…/)).toBeInTheDocument();
  });

  it('shows why the backend refused a run', async () => {
    routeGet([makeAsset()]);
    mockedPost.mockRejectedValue(
      new AxiosError('refused', 'ERR_BAD_REQUEST', undefined, undefined, {
        status: 409,
        statusText: 'Conflict',
        headers: {},
        config: { headers: new AxiosHeaders() },
        data: { detail: DISCOVERY_DISABLED },
      }),
    );

    renderPage(<WatchlistPage />);
    await screen.findByText(/The weekly update is off\./);
    await userEvent.click(screen.getByRole('button', { name: 'Discover' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      `Could not start the watchlist run. ${DISCOVERY_DISABLED}`,
    );
  });

  it('says that the weekly update will fill an empty watchlist when a target is set', async () => {
    routeGet([], { state: WITH_TARGET });

    renderPage(<WatchlistPage />);

    expect(
      await screen.findByText('Your watchlist is empty. The weekly update will fill it.'),
    ).toBeInTheDocument();
  });
});
