import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AxiosError } from 'axios';
import type { ReactNode } from 'react';
import { DashboardPage } from './DashboardPage';
import { apiClient } from '../../api/client';
import { makeAiCosts, makeHoldingsOverlap, makeOverview, makeSession } from './fixtures';
import type { DashboardOverview, HealthResponse } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn() },
  getHealth: vi.fn(() =>
    Promise.resolve({ status: 'ok', database: 'connected' }),
  ),
}));

const mockedGet = vi.mocked(apiClient.get);

const sessions = [
  makeSession({ id: 'a', label: 'Portfolio A', current_value: 11000, pnl: 1000 }),
  makeSession({ id: 'b', label: 'Portfolio B', current_value: 20000, pnl: 0 }),
];

const overview1M: DashboardOverview = makeOverview({
  range: '1M',
  sessions,
  universe_performers: {
    best: [{ asset_id: 1, ticker: 'TECH', name: 'Tech Co', return_pct: 0.2 }],
    worst: [{ asset_id: 2, ticker: 'FIN', name: 'Fin Co', return_pct: -0.1 }],
  },
});

const overviewYTD: DashboardOverview = makeOverview({
  range: 'YTD',
  sessions,
  universe_performers: {
    best: [{ asset_id: 3, ticker: 'GOLD', name: 'Gold Co', return_pct: 0.5 }],
    worst: [{ asset_id: 2, ticker: 'FIN', name: 'Fin Co', return_pct: -0.3 }],
  },
});

const health: HealthResponse = { status: 'ok', database: 'connected' };

type GetConfig = { params?: { range?: string } };

function renderWithClient(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('DashboardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedGet.mockImplementation((url: string, config?: unknown) => {
      if (url.includes('/dashboard/holdings-overlap')) {
        return Promise.resolve({ data: makeHoldingsOverlap() });
      }
      if (url.includes('/dashboard/ai-costs')) {
        return Promise.resolve({ data: makeAiCosts() });
      }
      if (url.includes('/dashboard/overview')) {
        const range = (config as GetConfig | undefined)?.params?.range;
        return Promise.resolve({
          data: range === 'YTD' ? overviewYTD : overview1M,
        });
      }
      if (url.includes('/health')) return Promise.resolve({ data: health });
      return Promise.resolve({ data: {} });
    });
  });

  it('renders the hero tiles and sections for the default range', async () => {
    renderWithClient(<DashboardPage />);
    expect(await screen.findByText('Total value')).toBeInTheDocument();
    // both sessions selected by default: $11,000 + $20,000
    expect(screen.getByText('$31,000.00')).toBeInTheDocument();
    expect(screen.getByText('Portfolio leaderboard')).toBeInTheDocument();
    expect(screen.getByText('Automation')).toBeInTheDocument();
    expect(screen.getByText('Recent activity')).toBeInTheDocument();
    expect(screen.getByText('Top performers')).toBeInTheDocument();
  });

  it('shows the broker account tile independent of the range', async () => {
    const accountData = {
      broker_available: true,
      reason: null,
      account: { cash: 100000, buying_power: 100000, portfolio_value: 100000, currency: 'USD', cash_buying_power: null },
      cash_check: {
        contributors: [],
        committed_total: 75000,
        account_cash: 100000,
        difference: 25000,
        shortfall: false,
        reported_cash: 100000,
        short_proceeds: 0,
      },
      open_orders: [],
      positions: [],
      unresolved_orders: [],
    };
    const base = mockedGet.getMockImplementation()!;
    mockedGet.mockImplementation((url: string, config?: unknown) =>
      url === '/api/v1/account'
        ? Promise.resolve({ data: accountData })
        : base(url, config as never),
    );

    renderWithClient(<DashboardPage />);

    expect(await screen.findByText('Account & health')).toBeInTheDocument();
    expect(screen.getByTestId('health-section')).toBeInTheDocument();
    expect(await screen.findByTestId('free-capital')).toHaveTextContent('$25,000.00');

    await userEvent.click(screen.getByRole('button', { name: 'YTD' }));
    await waitFor(() => expect(screen.getByText('GOLD')).toBeInTheDocument());
    expect(screen.getByTestId('free-capital')).toHaveTextContent('$25,000.00');
    expect(
      mockedGet.mock.calls.filter((c) => c[0] === '/api/v1/account'),
    ).toHaveLength(1);
  });

  it('renders the AI cost panel above the market-performers tiles', async () => {
    renderWithClient(<DashboardPage />);
    const panelHeading = await screen.findByText('AI cost per portfolio & orchestrator');
    const performersHeading = await screen.findByText('Market performers');
    // The AI cost panel precedes the market-performers tiles in document order.
    expect(
      panelHeading.compareDocumentPosition(performersHeading) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // It renders the cost from the separate ai-costs fetch (row + total both $1.50).
    expect(screen.getAllByText('$1.50')).toHaveLength(2);
  });

  it('refetches keyed by range and updates performers while balance stays stable', async () => {
    renderWithClient(<DashboardPage />);
    await screen.findByText('TECH');
    expect(screen.getByText('Sectors covered')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'YTD' }));

    await waitFor(() => expect(screen.getByText('GOLD')).toBeInTheDocument());
    expect(screen.queryByText('TECH')).not.toBeInTheDocument();
    // balance summary is range-independent — eligible count unchanged
    expect(screen.getByText('90')).toBeInTheDocument();
    expect(
      mockedGet.mock.calls.some(
        (c) =>
          String(c[0]).includes('/dashboard/overview') &&
          (c[1] as GetConfig | undefined)?.params?.range === 'YTD',
      ),
    ).toBe(true);
  });

  it('keeps the page mounted while a new range loads instead of a full-page reload', async () => {
    // A deferred YTD response lets us observe the in-flight window.
    let resolveYtd!: (value: { data: DashboardOverview }) => void;
    const ytdPending = new Promise<{ data: DashboardOverview }>((resolve) => {
      resolveYtd = resolve;
    });
    mockedGet.mockImplementation((url: string, config?: unknown) => {
      if (url.includes('/dashboard/holdings-overlap')) {
        return Promise.resolve({ data: makeHoldingsOverlap() });
      }
      if (url.includes('/dashboard/ai-costs')) {
        return Promise.resolve({ data: makeAiCosts() });
      }
      if (url.includes('/dashboard/overview')) {
        const range = (config as GetConfig | undefined)?.params?.range;
        if (range === 'YTD') return ytdPending;
        return Promise.resolve({ data: overview1M });
      }
      if (url.includes('/health')) return Promise.resolve({ data: health });
      return Promise.resolve({ data: {} });
    });

    renderWithClient(<DashboardPage />);
    await screen.findByText('TECH');

    await userEvent.click(screen.getByRole('button', { name: 'YTD' }));

    // While YTD is in flight the page does NOT collapse into the loading state;
    // the previous range's figures and surrounding chrome stay on screen.
    expect(screen.queryByText('Loading overview…')).not.toBeInTheDocument();
    expect(screen.getByText('$31,000.00')).toBeInTheDocument();
    expect(screen.getByText('TECH')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'YTD' })).toBeInTheDocument();
    // An unobtrusive "Updating…" status marks the interim refetch.
    expect(screen.getByText('Updating…')).toBeInTheDocument();

    resolveYtd({ data: overviewYTD });
    await waitFor(() => expect(screen.getByText('GOLD')).toBeInTheDocument());
    expect(screen.queryByText('Updating…')).not.toBeInTheDocument();
  });

  it('docks the range selector in the Performance band with an active-range phrase', async () => {
    renderWithClient(<DashboardPage />);
    const perfHeading = await screen.findByText(/^Performance ·/);
    expect(perfHeading).toHaveTextContent('over the past month');

    const band = perfHeading.closest('section') as HTMLElement;
    // the selector lives inside the Performance band, not beside the page title
    expect(
      within(band).getByRole('button', { name: '1M' }),
    ).toBeInTheDocument();
    const titleRow = screen.getByText('Dashboard').closest('div') as HTMLElement;
    expect(
      within(titleRow).queryByRole('button', { name: '1M' }),
    ).not.toBeInTheDocument();

    await userEvent.click(within(band).getByRole('button', { name: 'YTD' }));
    await waitFor(() =>
      expect(screen.getByText(/^Performance ·/)).toHaveTextContent(
        'year to date',
      ),
    );
  });

  it('marks the value band live and keeps the current value stable across ranges', async () => {
    renderWithClient(<DashboardPage />);
    await screen.findByText('$31,000.00');
    // the point-in-time value band carries the live freshness chip
    const valueBand = screen.getByText('Portfolio value').closest('section') as HTMLElement;
    expect(within(valueBand).getByTestId('freshness-live')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'YTD' }));
    await screen.findByText('GOLD'); // range changed (performers re-ranked)
    // total value is point-in-time — unchanged by the range
    expect(screen.getByText('$31,000.00')).toBeInTheDocument();
  });

  it('shows a universe performers range chip while the balance stays range-independent', async () => {
    renderWithClient(<DashboardPage />);
    await screen.findByText('TECH');
    expect(screen.getByTestId('performers-range-chip')).toHaveTextContent(
      'the past month',
    );
    expect(screen.getByText('90')).toBeInTheDocument(); // eligible count

    await userEvent.click(screen.getByRole('button', { name: 'YTD' }));
    await screen.findByText('GOLD');
    expect(screen.getByTestId('performers-range-chip')).toHaveTextContent(
      'year to date',
    );
    expect(screen.getByText('90')).toBeInTheDocument(); // balance unchanged
  });

  it('deselecting a portfolio re-aggregates tiles and drops its leaderboard row without refetching', async () => {
    renderWithClient(<DashboardPage />);
    await screen.findByText('$31,000.00');

    const overviewCallsBefore = mockedGet.mock.calls.filter((c) =>
      String(c[0]).includes('/dashboard/overview'),
    ).length;

    await userEvent.click(
      screen.getByRole('checkbox', { name: /Portfolio B/ }),
    );

    // the Total value hero tile recomputes to just Portfolio A
    const totalTile = () =>
      screen.getByText('Total value').closest('div')!.parentElement as HTMLElement;
    await waitFor(() =>
      expect(within(totalTile()).getByText('$11,000.00')).toBeInTheDocument(),
    );
    expect(within(totalTile()).queryByText('$31,000.00')).not.toBeInTheDocument();

    // leaderboard now links to only Portfolio A
    const leaderLinks = screen
      .getAllByRole('link')
      .filter((l) => l.getAttribute('href')?.startsWith('/paper-trading/'));
    expect(leaderLinks).toHaveLength(1);
    expect(leaderLinks[0]).toHaveTextContent('Portfolio A');

    const overviewCallsAfter = mockedGet.mock.calls.filter((c) =>
      String(c[0]).includes('/dashboard/overview'),
    ).length;
    expect(overviewCallsAfter).toBe(overviewCallsBefore);
  });

  it('shows a "Market open" status label when the market is open', async () => {
    mockedGet.mockImplementation((url: string) => {
      if (url.includes('/dashboard/holdings-overlap')) {
        return Promise.resolve({ data: makeHoldingsOverlap() });
      }
      if (url.includes('/dashboard/ai-costs')) {
        return Promise.resolve({ data: makeAiCosts() });
      }
      if (url.includes('/dashboard/overview')) {
        return Promise.resolve({
          data: makeOverview({ sessions, market_open: true }),
        });
      }
      if (url.includes('/health')) return Promise.resolve({ data: health });
      return Promise.resolve({ data: {} });
    });

    renderWithClient(<DashboardPage />);

    expect(await screen.findByText('Market open')).toBeInTheDocument();
    expect(screen.queryByText('Market closed')).not.toBeInTheDocument();
  });

  it('shows a "Market closed" status label when the market is closed', async () => {
    mockedGet.mockImplementation((url: string) => {
      if (url.includes('/dashboard/holdings-overlap')) {
        return Promise.resolve({ data: makeHoldingsOverlap() });
      }
      if (url.includes('/dashboard/ai-costs')) {
        return Promise.resolve({ data: makeAiCosts() });
      }
      if (url.includes('/dashboard/overview')) {
        return Promise.resolve({
          data: makeOverview({ sessions, market_open: false }),
        });
      }
      if (url.includes('/health')) return Promise.resolve({ data: health });
      return Promise.resolve({ data: {} });
    });

    renderWithClient(<DashboardPage />);

    expect(await screen.findByText('Market closed')).toBeInTheDocument();
    expect(screen.queryByText('Market open')).not.toBeInTheDocument();
  });

  it('replaces the spinner with an error state and retries on demand', async () => {
    let fail = true;
    mockedGet.mockImplementation((url: string) => {
      if (url.includes('/dashboard/overview')) {
        return fail
          ? Promise.reject(new AxiosError('timeout of 20000ms exceeded', 'ECONNABORTED'))
          : Promise.resolve({ data: overview1M });
      }
      if (url.includes('/dashboard/holdings-overlap')) {
        return Promise.resolve({ data: makeHoldingsOverlap() });
      }
      if (url.includes('/dashboard/ai-costs')) {
        return Promise.resolve({ data: makeAiCosts() });
      }
      return Promise.resolve({ data: health });
    });
    renderWithClient(<DashboardPage />);

    const alert = await screen.findByText('Overview unavailable');
    expect(alert.closest('[role="alert"]')).toHaveTextContent(/timed out/i);
    expect(screen.queryByText('Loading overview…')).not.toBeInTheDocument();

    fail = false;
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Total value')).toBeInTheDocument();
  });

  it('shows the broker-unreachable banner only when the overview says so', async () => {
    mockedGet.mockImplementation((url: string) => {
      if (url.includes('/dashboard/overview')) {
        return Promise.resolve({
          data: makeOverview({ range: '1M', sessions, broker_reachable: false }),
        });
      }
      if (url.includes('/dashboard/holdings-overlap')) {
        return Promise.resolve({ data: makeHoldingsOverlap() });
      }
      if (url.includes('/dashboard/ai-costs')) {
        return Promise.resolve({ data: makeAiCosts() });
      }
      return Promise.resolve({ data: health });
    });
    renderWithClient(<DashboardPage />);

    expect(await screen.findByTestId('broker-unreachable-banner')).toHaveTextContent(
      'Broker unreachable — showing last known values',
    );
  });

  it('hides the banner when the broker is reachable', async () => {
    renderWithClient(<DashboardPage />);
    await screen.findByText('Total value');
    expect(screen.queryByTestId('broker-unreachable-banner')).not.toBeInTheDocument();
  });

  it('renders the Portfolio behaviour band after Performance with current-holdings marking', async () => {
    renderWithClient(<DashboardPage />);
    const heading = await screen.findByText('Portfolio behaviour');
    const perfHeading = screen.getByText(/^Performance ·/);
    expect(
      perfHeading.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    const band = heading.closest('section') as HTMLElement;
    expect(within(band).getByTestId('freshness-live')).toBeInTheDocument();
    expect(within(band).getByText('Current holdings')).toBeInTheDocument();
    expect(await within(band).findByText('82%')).toBeInTheDocument();
  });

  it('does not refetch holdings overlap or change it when the range changes', async () => {
    renderWithClient(<DashboardPage />);
    const heading = await screen.findByText('Portfolio behaviour');
    const band = heading.closest('section') as HTMLElement;
    await within(band).findByText('82%');
    const overlapCalls = () =>
      mockedGet.mock.calls.filter((c) => String(c[0]).includes('/dashboard/holdings-overlap'))
        .length;
    const before = overlapCalls();

    await userEvent.click(screen.getByRole('button', { name: 'YTD' }));
    await waitFor(() => expect(screen.getByText('GOLD')).toBeInTheDocument());

    expect(overlapCalls()).toBe(before);
    expect(within(band).getByText('82%')).toBeInTheDocument();
    expect(within(band).queryByText(/year to date/)).not.toBeInTheDocument();
  });

  it('keeps the rest of the dashboard when the holdings-overlap request fails', async () => {
    const base = mockedGet.getMockImplementation()!;
    mockedGet.mockImplementation((url: string, config?: unknown) =>
      url.includes('/dashboard/holdings-overlap')
        ? Promise.reject(new AxiosError('boom', 'ERR_BAD_RESPONSE'))
        : base(url, config as never),
    );
    renderWithClient(<DashboardPage />);

    expect(await screen.findByText('Total value')).toBeInTheDocument();
    expect(screen.getByText('Portfolio leaderboard')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        mockedGet.mock.calls.some((c) => String(c[0]).includes('/dashboard/holdings-overlap')),
      ).toBe(true),
    );
    expect(screen.queryByText('Portfolio behaviour')).not.toBeInTheDocument();
  });
});
