import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { PaperTradingPage } from './PaperTradingPage';
import { apiClient } from '../../api/client';
import { formatAge } from '../../lib/format';
import { CRYPTO, MIDCAP, SP500, UNIVERSES_URL } from '../../lib/universeFixtures';
import type { PaperTradingSession } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

const session: PaperTradingSession = {
  id: 's1',
  portfolio_id: 'p1',
  portfolio_name: 'Aggressive Jolly Wozniak',
  strategy_key: 'ai-momentum',
  status: 'active',
  allocated_capital: 100000,
  contributed_capital: 100000,
  max_allocation_pct: 0.25,
  created_at: '2026-09-10T00:00:00Z',
  updated_at: '2026-09-12T00:00:00Z',
  last_run_at: '2026-09-12T09:30:00Z',
  total_trades: 12,
  total_pnl: 1500,
  session_metadata: null,
  schedule_mode: 'DAILY_REBALANCING',
  rebalance_cadence: 'daily',
  archived_at: null,
  rebalance_prompt_version: 1,
  benchmark: 'SP500',
  asset_types: 'both',
  universe: 'sp500',
  use_technical_indicators: false,
  stop_loss_enabled: false,
  stop_loss_pct: null,
  risk_guardrails_enabled: false,
  max_asset_class_pct: null,
  min_positions: null,
  max_invested_pct: null,
  learning_feedback_enabled: false,
  learning_feedback_window: null,
  use_fundamentals: false,
  use_price_ml: false,
  use_news_sentiment: false,
  include_watchlist: false,
  churn_control_enabled: false,
  churn_min_trade_usd: 100,
  churn_drift_band_pct: 0.02,
  churn_min_holding_days: 5,
  model: 'gpt-5-mini',
  current_value: 101500,
  realised_pnl: 1500,
  unrealised_pnl: 300,
  holdings: ['AAPL', 'MSFT', 'NVDA'],
};

function routeGet(sessions: PaperTradingSession[]) {
  return (url: string) =>
    Promise.resolve({
      data: url === UNIVERSES_URL ? [SP500, MIDCAP, CRYPTO] : { items: sessions, total: sessions.length },
    });
}

function renderWithClient(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('PaperTradingPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders a session row linking to its detail page', async () => {
    mockedGet.mockImplementation(routeGet([session]));

    renderWithClient(<PaperTradingPage />);

    const link = await screen.findByRole('link', { name: 'Aggressive Jolly Wozniak' });
    expect(link).toHaveAttribute('href', '/portfolios/s1');
    // The strategy is shown as secondary context, not the primary label.
    expect(screen.getByText('ai-momentum')).toBeInTheDocument();
    expect(screen.getByText('active')).toBeInTheDocument();
    expect(screen.getByText('12')).toBeInTheDocument();
  });

  it.each([
    ['ai_buy_hold', 'AI-managed'],
    ['technical_rules', 'Rules with indicators'],
    ['ranking_rules', 'Rules without indicators'],
  ])('says what manages a %s portfolio', async (key, label) => {
    mockedGet.mockImplementation(routeGet([{ ...session, strategy_key: key }]));

    renderWithClient(<PaperTradingPage />);

    expect(await screen.findByText(label)).toBeInTheDocument();
  });

  it('shows the universes of each portfolio', async () => {
    mockedGet.mockImplementation(
      routeGet([
        { ...session, id: 's1', portfolio_name: 'Mixed', asset_types: 'both' },
        { ...session, id: 's2', portfolio_name: 'Shares', asset_types: 'stocks' },
        { ...session, id: 's3', portfolio_name: 'Coins', asset_types: 'crypto' },
        {
          ...session,
          id: 's4',
          portfolio_name: 'Rules',
          strategy_key: 'technical_rules',
          universe: 'sp_midcap_400',
        },
      ]),
    );

    renderWithClient(<PaperTradingPage />);

    await screen.findByText('Mixed');
    const row = (name: string) => within(screen.getByRole('row', { name: new RegExp(name) }));
    expect(row('Mixed').getByText('· S&P 500 + Crypto')).toBeInTheDocument();
    expect(row('Shares').getByText('· S&P 500')).toBeInTheDocument();
    expect(row('Coins').getByText('· Crypto')).toBeInTheDocument();
    expect(row('Rules').getByText('· S&P MidCap 400')).toBeInTheDocument();
  });

  it('counts the open positions of a portfolio', async () => {
    mockedGet.mockImplementation(routeGet([session]));

    renderWithClient(<PaperTradingPage />);

    const link = await screen.findByRole('link', {
      name: 'Aggressive Jolly Wozniak',
    });
    const row = link.closest('tr') as HTMLElement;
    expect(within(row).getByText('3')).toBeInTheDocument();
  });

  it('renders the schedule as a compact badge with the full label on hover', async () => {
    mockedGet.mockImplementation(routeGet([session]));

    renderWithClient(<PaperTradingPage />);

    const link = await screen.findByRole('link', {
      name: 'Aggressive Jolly Wozniak',
    });
    const row = link.closest('tr') as HTMLElement;
    // The daily-rebalancing session collapses to a "D" glyph that exposes the
    // full schedule via its accessible label / title.
    const badge = within(row).getByLabelText('Daily rebalancing');
    expect(badge).toHaveTextContent('D');
    expect(badge).toHaveAttribute('title', 'Daily rebalancing');
  });

  it('shows the portfolio age with the exact creation date on hover', async () => {
    mockedGet.mockImplementation(routeGet([session]));

    renderWithClient(<PaperTradingPage />);

    const link = await screen.findByRole('link', {
      name: 'Aggressive Jolly Wozniak',
    });
    const row = link.closest('tr') as HTMLElement;
    // The age cell reads as the same compact duration formatAge produces, and
    // exposes the exact creation date via its title (hover) attribute.
    const expectedAge = formatAge(session.created_at);
    const ageCell = within(row).getByText(expectedAge);
    expect(ageCell).toHaveAttribute(
      'title',
      new Date(session.created_at).toLocaleString(),
    );
  });

  it('renders the live value + realised + unrealised triple in the row', async () => {
    mockedGet.mockImplementation(routeGet([session]));

    renderWithClient(<PaperTradingPage />);

    const link = await screen.findByRole('link', {
      name: 'Aggressive Jolly Wozniak',
    });
    const row = link.closest('tr') as HTMLElement;
    expect(within(row).getByText('$101,500.00')).toBeInTheDocument(); // value
    expect(within(row).getByText('$1,500.00')).toBeInTheDocument(); // realised
    expect(within(row).getByText('$300.00')).toBeInTheDocument(); // unrealised
  });

  it('opens the AI build form in a modal only after the trigger is activated, and dismisses it', async () => {
    mockedGet.mockImplementation(routeGet([session]));
    const user = userEvent.setup();

    renderWithClient(<PaperTradingPage />);

    // The form is not mounted until the user opens it.
    await screen.findByRole('link', { name: 'Aggressive Jolly Wozniak' });
    expect(
      screen.queryByRole('heading', { name: 'Build an AI portfolio' }),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole('button', { name: 'New portfolio' }),
    );

    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByRole('heading', { name: 'Build an AI portfolio' }),
    ).toBeInTheDocument();

    // Dismissing via the close control hides the form again.
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));
    expect(
      screen.queryByRole('heading', { name: 'Build an AI portfolio' }),
    ).not.toBeInTheDocument();
  });

  it('falls back to the strategy label when the portfolio name is missing', async () => {
    const unnamed: PaperTradingSession = { ...session, portfolio_name: null };
    mockedGet.mockResolvedValue({ data: { items: [unnamed], total: 1 } });

    renderWithClient(<PaperTradingPage />);

    const link = await screen.findByRole('link', { name: 'ai-momentum' });
    expect(link).toHaveAttribute('href', '/portfolios/s1');
  });

  it('lists sessions by creation date, oldest first (tie-broken by id)', async () => {
    const mk = (id: string, name: string, createdAt: string): PaperTradingSession => ({
      ...session,
      id,
      portfolio_name: name,
      created_at: createdAt,
    });
    // Supplied out of order; the page must render them oldest-created first.
    mockedGet.mockResolvedValue({
      data: {
        items: [
          mk('s-b', 'Beta', '2026-09-10T00:00:00Z'),
          mk('s-a', 'Alpha', '2026-09-08T00:00:00Z'),
          mk('s-c', 'Gamma', '2026-09-09T00:00:00Z'),
        ],
        total: 3,
      },
    });

    renderWithClient(<PaperTradingPage />);

    await screen.findByRole('link', { name: 'Alpha' });
    const order = screen
      .getAllByRole('link')
      .map((el) => el.textContent)
      .filter((text) => ['Alpha', 'Beta', 'Gamma'].includes(text ?? ''));
    expect(order).toEqual(['Alpha', 'Gamma', 'Beta']);
  });

  it('shows an empty state with no sessions', async () => {
    mockedGet.mockResolvedValue({ data: { items: [], total: 0 } });

    renderWithClient(<PaperTradingPage />);

    expect(
      await screen.findByText(/No portfolios yet/i),
    ).toBeInTheDocument();
  });

  it('renders the session comparison chart panel above the sessions list', async () => {
    mockedGet.mockImplementation((url: string) => {
      if (url.endsWith('/value-history-comparison')) {
        return Promise.resolve({
          data: {
            sessions: [
              {
                session_id: 's1',
                label: 'Aggressive Jolly Wozniak',
                allocated_capital: 100000,
                contributed_capital: 100000,
                points: [
                  { snapshot_date: '2026-01-04', total_value: 100000 },
                  { snapshot_date: '2026-01-05', total_value: 101000 },
                ],
              },
            ],
          },
        });
      }
      return Promise.resolve({ data: { items: [session], total: 1 } });
    });

    renderWithClient(<PaperTradingPage />);

    expect(
      await screen.findByRole('heading', { name: 'Session comparison' }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('img', { name: /return percent/i }),
    ).toBeInTheDocument();
  });

  it('toggling "Show archived" refetches with include_archived', async () => {
    mockedGet.mockResolvedValue({ data: { items: [session], total: 1 } });
    const user = userEvent.setup();

    renderWithClient(<PaperTradingPage />);
    await screen.findByRole('link', { name: 'Aggressive Jolly Wozniak' });

    // The default list request omits the flag.
    expect(mockedGet).toHaveBeenCalledWith(
      '/api/v1/paper-trading/sessions',
      { params: { limit: 50 } },
    );

    await user.click(screen.getByLabelText(/Show archived/i));

    await waitFor(() => {
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/paper-trading/sessions',
        { params: { limit: 50, include_archived: true } },
      );
    });
  });

  it('shows the Archived badge for an archived session in the row', async () => {
    const archived: PaperTradingSession = {
      ...session,
      status: 'stopped',
      archived_at: '2026-09-16T00:00:00Z',
    };
    mockedGet.mockResolvedValue({ data: { items: [archived], total: 1 } });

    renderWithClient(<PaperTradingPage />);
    await screen.findByRole('link', { name: 'Aggressive Jolly Wozniak' });
    expect(screen.getByText('Archived')).toBeInTheDocument();
  });
});
