import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { RunsPage } from './RunsPage';
import { apiClient } from '../../api/client';
import type { AIPortfolioEvent, UniverseUpdate, WatchlistUpdate } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

function makeRun(overrides: Partial<AIPortfolioEvent> = {}): AIPortfolioEvent {
  return {
    id: 'evt-1',
    session_id: 's1',
    portfolio_id: 'p1',
    event_type: 'rebalance',
    status: 'succeeded',
    request_payload: null,
    result_payload: null,
    actions_taken: [{ ticker: 'AAPL' }],
    research: [{ query: 'q', results: null, error: null }],
    trend_context: null,
    error: null,
    duration_ms: 1200,
    model: null,
    created_at: '2026-09-14T00:00:00Z',
    updated_at: '2026-09-14T00:00:00Z',
    ...overrides,
  };
}

function makeUpdate(overrides: Partial<WatchlistUpdate> = {}): WatchlistUpdate {
  return {
    id: 5,
    started_at: '2026-09-15T15:30:00Z',
    finished_at: '2026-09-15T15:30:02.500Z',
    status: 'succeeded',
    target_size: 14,
    added: [
      { ticker: 'NEW', name: 'New Corp', reason: 'Fast growth.' },
      { ticker: 'NEXT', name: 'Next Corp', reason: 'New market.' },
    ],
    removed: [{ ticker: 'OLD', name: 'Old Corp', reason: 'Growth has stalled.' }],
    error: null,
    ...overrides,
  };
}

function makeUniverseUpdate(overrides: Partial<UniverseUpdate> = {}): UniverseUpdate {
  return {
    id: 8,
    universe: 'sp500',
    started_at: '2026-09-17T14:10:00Z',
    finished_at: '2026-09-17T14:10:03Z',
    status: 'succeeded',
    target_stocks: 130,
    added: [
      { ticker: 'LIN', name: 'Linde', reason: 'Fills the sector.' },
      { ticker: 'SHW', name: 'Sherwin-Williams', reason: 'Fills the sector.' },
    ],
    removed: [{ ticker: 'AES', name: 'AES Corp', reason: 'Not in the S&P 500.' }],
    moved: [{ ticker: 'HOOD', name: 'Robinhood', reason: 'Joined the S&P 500.' }],
    error: null,
    ...overrides,
  };
}

const RUNS_URL = '/api/v1/ai-portfolio/runs';
const UPDATES_URL = '/api/v1/watchlist/updates';
const UNIVERSE_URL = '/api/v1/universe/updates';

function routeGet({
  runs = [],
  updates = [],
  universeUpdates = [],
}: {
  runs?: AIPortfolioEvent[];
  updates?: WatchlistUpdate[];
  universeUpdates?: UniverseUpdate[];
}) {
  mockedGet.mockImplementation((url: string) => {
    const items =
      url === UPDATES_URL ? updates : url === UNIVERSE_URL ? universeUpdates : runs;
    return Promise.resolve({ data: { items, total: items.length } });
  });
}

function requestedUrls(): string[] {
  return mockedGet.mock.calls.map(([url]) => url);
}

function time(timestamp: string): string {
  return new Date(timestamp).toLocaleString();
}

function renderPage(ui: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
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

describe('RunsPage', () => {
  it('lists AI runs with a link to each run detail', async () => {
    routeGet({ runs: [makeRun()] });

    renderPage(<RunsPage />);

    const link = await screen.findByRole('link', {
      name: new Date('2026-09-14T00:00:00Z').toLocaleString(),
    });
    expect(link).toHaveAttribute('href', '/runs/evt-1');
    expect(screen.getByText('1 total')).toBeInTheDocument();
    // Action + research counts surface in the row.
    const row = link.closest('tr') as HTMLElement;
    expect(within(row).getByText('rebalance')).toBeInTheDocument();
  });

  it('shows an empty state when there are no runs', async () => {
    routeGet({});

    renderPage(<RunsPage />);

    expect(await screen.findByText(/No runs yet/)).toBeInTheDocument();
  });

  it('passes the event_type filter when a type is selected', async () => {
    routeGet({});

    renderPage(<RunsPage />);
    await screen.findByText(/No runs yet/);

    await userEvent.click(screen.getByRole('button', { name: 'Builds' }));

    // The most recent request carries the build filter.
    const lastCall = mockedGet.mock.calls.at(-1);
    expect(lastCall?.[0]).toBe('/api/v1/ai-portfolio/runs');
    expect(lastCall?.[1]).toMatchObject({
      params: expect.objectContaining({ event_type: 'build' }),
    });
  });

  it('lists watchlist updates and runs together, newest first', async () => {
    routeGet({
      runs: [
        makeRun({ id: 'after', created_at: '2026-09-16T00:00:00Z' }),
        makeRun({ id: 'before', created_at: '2026-09-14T00:00:00Z' }),
      ],
      updates: [makeUpdate()],
    });

    renderPage(<RunsPage />);
    await screen.findByRole('link', { name: time('2026-09-15T15:30:00Z') });

    const targets = screen
      .getAllByRole('link')
      .map((link) => link.getAttribute('href'))
      .filter((href) => href?.startsWith('/runs/'));
    expect(targets).toEqual(['/runs/after', '/runs/watchlist/5', '/runs/before']);
    expect(screen.getByText('3 total')).toBeInTheDocument();
  });

  it('shows the values of a watchlist update', async () => {
    routeGet({ updates: [makeUpdate()] });

    renderPage(<RunsPage />);

    const link = await screen.findByRole('link', { name: time('2026-09-15T15:30:00Z') });
    const cells = within(link.closest('tr') as HTMLElement).getAllByRole('cell');
    expect(cells.map((cell) => cell.textContent)).toEqual([
      time('2026-09-15T15:30:00Z'),
      'Watchlist update',
      'succeeded',
      '3',
      '—',
      '2500 ms',
      '—',
    ]);
  });

  it('shows no duration while an update is running', async () => {
    routeGet({
      updates: [makeUpdate({ status: 'running', finished_at: null, added: [], removed: [] })],
    });

    renderPage(<RunsPage />);

    const row = (await screen.findByText('running')).closest('tr') as HTMLElement;
    expect(within(row).queryByText(/ms$/)).not.toBeInTheDocument();
  });

  it('shows only watchlist updates with the watchlist filter', async () => {
    routeGet({ runs: [makeRun()], updates: [makeUpdate()] });

    renderPage(<RunsPage />);
    await screen.findByText('2 total');
    mockedGet.mockClear();
    await userEvent.click(screen.getByRole('button', { name: 'Watchlist' }));

    expect(await screen.findByText('1 total')).toBeInTheDocument();
    expect(screen.getByText('Watchlist update')).toBeInTheDocument();
    expect(screen.queryByText('rebalance')).not.toBeInTheDocument();
    expect(requestedUrls()).not.toContain(RUNS_URL);
  });

  it('shows no watchlist update with another filter', async () => {
    routeGet({ runs: [makeRun()], updates: [makeUpdate()] });

    renderPage(<RunsPage />);
    await screen.findByText('2 total');
    mockedGet.mockClear();
    await userEvent.click(screen.getByRole('button', { name: 'Rebalances' }));

    expect(await screen.findByText('1 total')).toBeInTheDocument();
    expect(screen.queryByText('Watchlist update')).not.toBeInTheDocument();
    expect(requestedUrls()).toEqual([RUNS_URL]);
  });

  it('says when the watchlist has not been updated yet', async () => {
    routeGet({ runs: [makeRun()] });

    renderPage(<RunsPage />);
    await userEvent.click(screen.getByRole('button', { name: 'Watchlist' }));

    expect(await screen.findByText('The watchlist has not been updated yet.')).toBeInTheDocument();
  });

  it('lists universe updates with the other entries, newest first', async () => {
    routeGet({
      runs: [makeRun({ id: 'middle', created_at: '2026-09-16T00:00:00Z' })],
      updates: [makeUpdate()],
      universeUpdates: [makeUniverseUpdate()],
    });

    renderPage(<RunsPage />);
    await screen.findByText('3 total');

    const targets = screen
      .getAllByRole('link')
      .map((link) => link.getAttribute('href'))
      .filter((href) => href?.startsWith('/runs/'));
    expect(targets).toEqual(['/runs/universe/8', '/runs/middle', '/runs/watchlist/5']);
  });

  it('shows the values of a universe update', async () => {
    routeGet({ universeUpdates: [makeUniverseUpdate()] });

    renderPage(<RunsPage />);

    const link = await screen.findByRole('link', { name: time('2026-09-17T14:10:00Z') });
    const cells = within(link.closest('tr') as HTMLElement).getAllByRole('cell');
    expect(cells.map((cell) => cell.textContent)).toEqual([
      time('2026-09-17T14:10:00Z'),
      'Universe update: S&P 500',
      'succeeded',
      '2 added, 1 removed, 1 moved',
      '—',
      '3000 ms',
      '—',
    ]);
  });

  it('shows only universe updates with the universe filter', async () => {
    routeGet({
      runs: [makeRun()],
      updates: [makeUpdate()],
      universeUpdates: [makeUniverseUpdate()],
    });

    renderPage(<RunsPage />);
    await screen.findByText('3 total');
    mockedGet.mockClear();
    await userEvent.click(screen.getByRole('button', { name: 'Universe' }));

    expect(await screen.findByText('1 total')).toBeInTheDocument();
    expect(screen.getByText('Universe update: S&P 500')).toBeInTheDocument();
    expect(screen.queryByText('Watchlist update')).not.toBeInTheDocument();
    expect(requestedUrls()).not.toContain(RUNS_URL);
    expect(requestedUrls()).not.toContain(UPDATES_URL);
  });

  it('names the universe of each universe update', async () => {
    routeGet({
      universeUpdates: [
        makeUniverseUpdate(),
        makeUniverseUpdate({ id: 9, universe: 'sp_midcap_400' }),
      ],
    });

    renderPage(<RunsPage />);

    expect(await screen.findByText('Universe update: S&P 500')).toBeInTheDocument();
    expect(screen.getByText('Universe update: S&P MidCap 400')).toBeInTheDocument();
  });

  it('says when the universe has not been updated yet', async () => {
    routeGet({ runs: [makeRun()] });

    renderPage(<RunsPage />);
    await userEvent.click(screen.getByRole('button', { name: 'Universe' }));

    expect(await screen.findByText('No universe has been updated yet.')).toBeInTheDocument();
  });

  it.each([RUNS_URL, UPDATES_URL, UNIVERSE_URL])('shows an error when %s fails', async (failingUrl) => {
    mockedGet.mockImplementation((url: string) =>
      url === failingUrl
        ? Promise.reject(new Error('boom'))
        : Promise.resolve({ data: { items: [], total: 0 } }),
    );

    renderPage(<RunsPage />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load runs');
    expect(screen.queryByText(/No runs yet/)).not.toBeInTheDocument();
  });
});
