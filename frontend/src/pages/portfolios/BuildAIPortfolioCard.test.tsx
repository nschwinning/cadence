import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { BuildAIPortfolioCard } from './BuildAIPortfolioCard';
import { apiClient } from '../../api/client';
import { aiPortfolioKeys } from '../../api/aiPortfolio';
import {
  CRYPTO,
  EMPTY_MIDCAP,
  MIDCAP,
  SMALLCAP,
  SP500,
  UNIVERSES_URL,
} from '../../lib/universeFixtures';
import type { AIEventStatus, AIPortfolioEvent, Universe } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);

function makeEvent(status: AIEventStatus): AIPortfolioEvent {
  return {
    id: 'evt-1',
    session_id: 'sess-1',
    portfolio_id: 'port-1',
    event_type: 'build',
    status,
    request_payload: null,
    result_payload: null,
    actions_taken: null,
    research: null,
    trend_context: null,
    error: null,
    duration_ms: null,
    model: null,
    created_at: '2026-09-14T00:00:00Z',
    updated_at: '2026-09-14T00:00:00Z',
  };
}

const BENCHMARKS = [
  { id: 'SP500', name: 'S&P 500' },
  { id: 'DJIA', name: 'Dow Jones Industrial Average' },
  { id: 'SP_MIDCAP_400', name: 'S&P MidCap 400' },
  { id: 'SP_SMALLCAP_600', name: 'S&P SmallCap 600' },
];

const MODELS = [
  { id: 'gpt-5-mini', name: 'GPT-5 Mini' },
  { id: 'gpt-5.6-luna', name: 'GPT-5.6 Luna' },
  { id: 'gpt-6-luna', name: 'GPT-6 Luna' },
];

/**
 * Route GETs: the benchmark catalog and the model catalog for their endpoints,
 * the build event otherwise.
 */
function routeGet(
  status: () => AIEventStatus,
  universes: readonly Universe[] = [SP500, MIDCAP, SMALLCAP, CRYPTO],
) {
  return (url: string) => {
    if (url === UNIVERSES_URL) return Promise.resolve({ data: universes });
    if (url.endsWith('/paper-trading/benchmarks')) {
      return Promise.resolve({ data: BENCHMARKS });
    }
    if (url.endsWith('/paper-trading/models')) {
      return Promise.resolve({ data: MODELS });
    }
    return Promise.resolve({ data: makeEvent(status()) });
  };
}

function renderWithClient(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const utils = render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
  return { ...utils, queryClient };
}

/**
 * Pick a rebalance cadence radio. Cadence is a required choice with no
 * pre-selected default, so most submit paths must choose one first (defaulting
 * these tests to Daily) before the Build button is enabled.
 */
async function chooseCadence(
  user: ReturnType<typeof userEvent.setup>,
  cadence: RegExp = /Daily/,
) {
  await user.click(screen.getByRole('radio', { name: cadence }));
}

describe('BuildAIPortfolioCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('does not render a candidate-tickers input (the AI uses the whole universe)', () => {
    renderWithClient(<BuildAIPortfolioCard />);

    expect(screen.queryByLabelText('Candidate tickers')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Max positions')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('checkbox', { name: /Allow short positions/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('checkbox', { name: /Allow the AI to add picks/i }),
    ).not.toBeInTheDocument();
  });

  it('starts a build with the default capital and asset scope, and updates to succeeded without manual refresh', async () => {
    let status: AIEventStatus = 'running';
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => status));
    const user = userEvent.setup();

    const { queryClient } = renderWithClient(<BuildAIPortfolioCard />);

    // The capital input defaults to the new $10,000, and asset scope to Both.
    expect(screen.getByLabelText('Capital ($)')).toHaveValue(10000);
    expect(screen.getByLabelText('Asset types')).toHaveValue('both');

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    // Running mode appears from the polled status, no user action needed.
    expect(await screen.findByText('Building portfolio…')).toBeInTheDocument();
    expect(mockedPost).toHaveBeenCalledWith('/api/v1/ai-portfolio/build', {
      allocated_capital: 10000,
      asset_types: 'both',
      rebalance_cadence: 'daily',
      universe: 'sp500',
      benchmark: 'SP500',
      model: 'gpt-6-luna',
      use_technical_indicators: false,
      use_fundamentals: false,
      use_price_ml: false,
      use_news_sentiment: false,
      include_watchlist: false,
      churn_control_enabled: true,
      churn_min_trade_usd: 100,
      churn_drift_band_pct: 0.02,
      churn_min_holding_days: 5,
      stop_loss_enabled: false,
      stop_loss_pct: null,
      risk_guardrails_enabled: false,
      max_allocation_pct: null,
      max_asset_class_pct: null,
      min_positions: null,
      max_invested_pct: null,
      learning_feedback_enabled: false,
      learning_feedback_window: null,
    });

    // Backend advances the event to terminal; force the poll's refetch (jsdom
    // does not fire the background interval) — the UI reacts on its own.
    status = 'succeeded';
    await queryClient.refetchQueries({
      queryKey: aiPortfolioKeys.buildStatus('evt-1'),
    });

    expect(await screen.findByText('Build succeeded')).toBeInTheDocument();
    // The build places no trades: the completion copy sets the deferred-allocation
    // expectation (empty now, allocated on the next rebalance) and never implies
    // any opening trades were placed.
    expect(
      screen.getByText(/allocated on its next rebalance/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/orders? placed/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Build another' })).toBeInTheDocument();
  });

  it('shows no opening-trades summary on completion even if actions are present', async () => {
    let status: AIEventStatus = 'running';
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    // Route the build event with a populated actions_taken to prove the UI never
    // renders an "N orders placed" style summary for a build result.
    mockedGet.mockImplementation((url: string) => {
      if (url === UNIVERSES_URL) return Promise.resolve({ data: [SP500, MIDCAP, SMALLCAP, CRYPTO] });
      if (url.endsWith('/paper-trading/benchmarks')) {
        return Promise.resolve({ data: BENCHMARKS });
      }
      if (url.endsWith('/paper-trading/models')) {
        return Promise.resolve({ data: MODELS });
      }
      return Promise.resolve({
        data: { ...makeEvent(status), actions_taken: ['bought AAPL', 'bought MSFT'] },
      });
    });
    const user = userEvent.setup();

    const { queryClient } = renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));
    await screen.findByText('Building portfolio…');

    status = 'succeeded';
    await queryClient.refetchQueries({
      queryKey: aiPortfolioKeys.buildStatus('evt-1'),
    });

    expect(await screen.findByText('Build succeeded')).toBeInTheDocument();
    expect(screen.queryByText(/orders? placed/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/added \d+ asset/i)).not.toBeInTheDocument();
  });

  it('renders no daily-rebalancing control and sends no daily_rebalancing key', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Daily rebalancing is no longer a checkbox opt-in — cadence is a required
    // radio choice, so there is no legacy daily_rebalancing checkbox.
    expect(
      screen.queryByRole('checkbox', { name: /daily rebalancing/i }),
    ).not.toBeInTheDocument();

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.not.objectContaining({ daily_rebalancing: expect.anything() }),
    );
  });

  // ---------------------------------------------------------------- cadence
  // Task 5.5: the cadence radio group has no pre-selected option and blocks
  // submission until one is chosen; the chosen cadence is sent with the build.

  it('pre-selects no cadence and blocks submission until one is chosen', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // No cadence radio starts checked.
    const radios = within(
      screen.getByRole('group', { name: 'Rebalance cadence' }),
    ).getAllByRole('radio');
    expect(radios).toHaveLength(3);
    radios.forEach((radio) => expect(radio).not.toBeChecked());

    // The invalid hint is shown and the Build button is disabled while unchosen.
    expect(
      screen.getByText('Select a rebalance cadence to continue.'),
    ).toBeInTheDocument();
    const submit = screen.getByRole('button', { name: 'Build portfolio' });
    expect(submit).toBeDisabled();

    // A disabled submit sends nothing.
    await user.click(submit);
    expect(mockedPost).not.toHaveBeenCalled();

    // Choosing a cadence clears the hint and enables submission.
    await chooseCadence(user, /Weekly/);
    expect(
      screen.queryByText('Select a rebalance cadence to continue.'),
    ).not.toBeInTheDocument();
    expect(submit).toBeEnabled();
  });

  it('sends the chosen rebalance cadence with the build request', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user, /Monthly/);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ rebalance_cadence: 'monthly' }),
    );
  });

  it('opts into the technical-indicator trend strategy when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked.
    const toggle = screen.getByRole('checkbox', {
      name: /Use technical-indicator trend strategy/i,
    });
    expect(toggle).not.toBeChecked();

    await user.click(toggle);
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ use_technical_indicators: true }),
    );
  });

  it('opts into the company-fundamentals strategy when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked.
    const toggle = screen.getByRole('checkbox', {
      name: /Use company fundamentals/i,
    });
    expect(toggle).not.toBeChecked();

    await user.click(toggle);
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ use_fundamentals: true }),
    );
  });

  it('sends company fundamentals disabled when the toggle is left off', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ use_fundamentals: false }),
    );
  });

  it('opts into the price-ML strategy when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked.
    const toggle = screen.getByRole('checkbox', { name: /Use price ML/i });
    expect(toggle).not.toBeChecked();

    await user.click(toggle);
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ use_price_ml: true }),
    );
  });

  it('sends price ML disabled when the toggle is left off', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ use_price_ml: false }),
    );
  });

  it('opts into the news-sentiment strategy when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked.
    const toggle = screen.getByRole('checkbox', { name: /Use news sentiment/i });
    expect(toggle).not.toBeChecked();

    await user.click(toggle);
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ use_news_sentiment: true }),
    );
  });

  it('sends news sentiment disabled when the toggle is left off', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ use_news_sentiment: false }),
    );
  });

  it('opts into including watchlist assets when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked.
    const toggle = screen.getByRole('checkbox', {
      name: /Include watchlist assets/i,
    });
    expect(toggle).not.toBeChecked();

    await user.click(toggle);
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ include_watchlist: true }),
    );
  });

  it('leaves watchlist assets excluded when the toggle is left off', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ include_watchlist: false }),
    );
  });

  it('opts into churn control with the default rule values', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    expect(screen.getByRole('checkbox', { name: /Reduce churn/i })).toBeChecked();
    expect(screen.getByLabelText('Minimum trade ($)')).toHaveValue(100);
    expect(screen.getByLabelText('Drift band (points)')).toHaveValue(2);
    expect(screen.getByLabelText('Minimum holding period (days)')).toHaveValue(5);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        churn_control_enabled: true,
        churn_min_trade_usd: 100,
        churn_drift_band_pct: 0.02,
        churn_min_holding_days: 5,
      }),
    );
  });

  it('sends edited churn values, with the drift band converted from points', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await user.clear(screen.getByLabelText('Minimum trade ($)'));
    await user.type(screen.getByLabelText('Minimum trade ($)'), '0');
    await user.clear(screen.getByLabelText('Drift band (points)'));
    await user.type(screen.getByLabelText('Drift band (points)'), '3.5');
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        churn_control_enabled: true,
        churn_min_trade_usd: 0,
        churn_drift_band_pct: 0.035,
        churn_min_holding_days: 5,
      }),
    );
  });

  it('hides the churn fields and sends churn control off when unticked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await user.click(screen.getByRole('checkbox', { name: /Reduce churn/i }));
    expect(screen.queryByLabelText('Minimum trade ($)')).not.toBeInTheDocument();
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    const payload = mockedPost.mock.calls[0][1] as Record<string, unknown>;
    expect(payload.churn_control_enabled).toBe(false);
    expect(payload).not.toHaveProperty('churn_min_trade_usd');
  });

  it('blocks the build while a churn value is out of range', async () => {
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.clear(screen.getByLabelText('Drift band (points)'));
    await user.type(screen.getByLabelText('Drift band (points)'), '60');

    expect(screen.getByRole('button', { name: 'Build portfolio' })).toBeDisabled();
    expect(mockedPost).not.toHaveBeenCalled();
  });

  it('enables the hard stop-loss with its threshold when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked and the threshold input is hidden.
    const toggle = screen.getByRole('checkbox', {
      name: /Enable hard stop-loss/i,
    });
    expect(toggle).not.toBeChecked();
    expect(
      screen.queryByLabelText('Stop-loss threshold (%)'),
    ).not.toBeInTheDocument();

    await user.click(toggle);

    // Enabling reveals the threshold input (defaults to 15%); change it to 20%.
    const threshold = screen.getByLabelText('Stop-loss threshold (%)');
    expect(threshold).toHaveValue(15);
    await user.clear(threshold);
    await user.type(threshold, '20');

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    // The percentage is sent as a fraction.
    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ stop_loss_enabled: true, stop_loss_pct: 0.2 }),
    );
  });

  it('sends the stop-loss disabled when the toggle is left off', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ stop_loss_enabled: false, stop_loss_pct: null }),
    );
  });

  it('enables risk guardrails with their parameters when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked and the params are hidden.
    const toggle = screen.getByRole('checkbox', {
      name: /Enable risk guardrails/i,
    });
    expect(toggle).not.toBeChecked();
    expect(screen.queryByLabelText('Max per asset (%)')).not.toBeInTheDocument();

    await user.click(toggle);

    // Enabling reveals the four params with their percentage/count defaults.
    const maxAsset = screen.getByLabelText('Max per asset (%)');
    const maxClass = screen.getByLabelText('Max per asset class (%)');
    const minPositions = screen.getByLabelText('Min positions');
    const maxInvested = screen.getByLabelText('Max invested (%)');
    expect(maxAsset).toHaveValue(25);
    expect(maxClass).toHaveValue(60);
    expect(minPositions).toHaveValue(5);
    expect(maxInvested).toHaveValue(95);

    await user.clear(maxAsset);
    await user.type(maxAsset, '20');

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    // Percentages are sent as fractions; the minimum is an integer count.
    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        risk_guardrails_enabled: true,
        max_allocation_pct: 0.2,
        max_asset_class_pct: 0.6,
        min_positions: 5,
        max_invested_pct: 0.95,
      }),
    );
  });

  it('hides the class cap and sends null for a stocks-only scope', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await user.click(
      screen.getByRole('checkbox', { name: /Enable risk guardrails/i }),
    );
    // An invalid class cap entered under "both" must not block a stocks-only build.
    const maxClass = screen.getByLabelText('Max per asset class (%)');
    await user.clear(maxClass);
    await user.selectOptions(screen.getByLabelText('Asset types'), 'stocks');

    expect(
      screen.queryByLabelText('Max per asset class (%)'),
    ).not.toBeInTheDocument();
    expect(screen.getByLabelText('Max per asset (%)')).toBeInTheDocument();

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        asset_types: 'stocks',
        risk_guardrails_enabled: true,
        max_allocation_pct: 0.25,
        max_asset_class_pct: null,
        max_invested_pct: 0.95,
      }),
    );
  });

  it('sends the guardrails disabled when the toggle is left off', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        risk_guardrails_enabled: false,
        max_allocation_pct: null,
        max_asset_class_pct: null,
        min_positions: null,
        max_invested_pct: null,
      }),
    );
  });

  it('enables learning feedback with its window when the toggle is checked', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // Defaults off: the toggle starts unchecked and the window input is hidden.
    const toggle = screen.getByRole('checkbox', {
      name: /Enable learning feedback/i,
    });
    expect(toggle).not.toBeChecked();
    expect(
      screen.queryByLabelText('Learning window (days)'),
    ).not.toBeInTheDocument();

    await user.click(toggle);

    // Enabling reveals the window input pre-filled with the configured default.
    const window = screen.getByLabelText('Learning window (days)');
    expect(window).toHaveValue(5);
    await user.clear(window);
    await user.type(window, '8');

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        learning_feedback_enabled: true,
        learning_feedback_window: 8,
      }),
    );
  });

  it('sends learning feedback disabled when the toggle is left off', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        learning_feedback_enabled: false,
        learning_feedback_window: null,
      }),
    );
  });

  it('sends the selected asset scope with the build request', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    await user.selectOptions(screen.getByLabelText('Asset types'), 'crypto');
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ asset_types: 'crypto' }),
    );
  });

  describe('universe choice', () => {
    beforeEach(() => {
      mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
      mockedGet.mockImplementation(routeGet(() => 'running'));
    });

    async function build(user: ReturnType<typeof userEvent.setup>) {
      await chooseCadence(user);
      await user.click(screen.getByRole('button', { name: 'Build portfolio' }));
    }

    it.each([MIDCAP, SMALLCAP])('builds with the $name and its benchmark', async (chosen) => {
      const user = userEvent.setup();
      renderWithClient(<BuildAIPortfolioCard />);

      const universe = screen.getByRole('radio', { name: chosen.name });
      await waitFor(() =>
        expect(universe).toHaveAccessibleDescription(
          new RegExp(`${chosen.eligible_stocks} eligible stocks`),
        ),
      );
      expect(screen.queryByRole('radio', { name: 'Crypto' })).not.toBeInTheDocument();
      expect(screen.getByRole('radio', { name: 'S&P 500' })).toBeChecked();
      await user.click(universe);
      await build(user);

      expect(mockedPost).toHaveBeenCalledWith(
        '/api/v1/ai-portfolio/build',
        expect.objectContaining({ universe: chosen.key, benchmark: chosen.benchmark }),
      );
    });

    it('keeps a benchmark the user chose before', async () => {
      const user = userEvent.setup();
      renderWithClient(<BuildAIPortfolioCard />);

      await screen.findByRole('option', { name: 'Dow Jones Industrial Average' });
      await user.selectOptions(screen.getByLabelText('Benchmark'), 'DJIA');
      await user.click(screen.getByRole('radio', { name: 'S&P MidCap 400' }));
      await build(user);

      expect(mockedPost).toHaveBeenCalledWith(
        '/api/v1/ai-portfolio/build',
        expect.objectContaining({ universe: 'sp_midcap_400', benchmark: 'DJIA' }),
      );
    });

    it('disables a universe without stocks and says why', async () => {
      mockedGet.mockImplementation(routeGet(() => 'running', [SP500, EMPTY_MIDCAP]));
      renderWithClient(<BuildAIPortfolioCard />);

      const midcap = screen.getByRole('radio', { name: 'S&P MidCap 400' });
      await waitFor(() => expect(midcap).toBeDisabled());
      expect(midcap).toHaveAccessibleDescription(/Has no stocks yet/);
    });

    it('offers no universe for crypto only and forgets one chosen before', async () => {
      const user = userEvent.setup();
      renderWithClient(<BuildAIPortfolioCard />);

      await user.click(screen.getByRole('radio', { name: 'S&P MidCap 400' }));
      await user.selectOptions(screen.getByLabelText('Asset types'), 'crypto');
      expect(screen.queryByRole('group', { name: 'Universe' })).not.toBeInTheDocument();
      expect(
        screen.getByText(/allocates across the assets of the Crypto universe/),
      ).toBeInTheDocument();
      await build(user);

      expect(mockedPost).toHaveBeenCalledWith(
        '/api/v1/ai-portfolio/build',
        expect.objectContaining({ asset_types: 'crypto', universe: 'sp500', benchmark: 'SP500' }),
      );
    });

    it.each<{ readonly assetTypes: 'stocks' | 'both'; readonly text: RegExp }>([
      {
        assetTypes: 'stocks',
        text: /across the stocks of the S&P MidCap 400 universe automatically/,
      },
      {
        assetTypes: 'both',
        text: /across the stocks of the S&P MidCap 400 universe and the assets of the Crypto universe automatically/,
      },
    ])('says where the assets come from for $assetTypes', async ({ assetTypes, text }) => {
      const user = userEvent.setup();
      renderWithClient(<BuildAIPortfolioCard />);

      await user.click(screen.getByRole('radio', { name: 'S&P MidCap 400' }));
      await user.selectOptions(screen.getByLabelText('Asset types'), assetTypes);

      expect(screen.getByText(text)).toBeInTheDocument();
    });

    it('names the reference index of the watchlist and the sale after a move', async () => {
      const user = userEvent.setup();
      renderWithClient(<BuildAIPortfolioCard />);

      const watchlist = screen.getByRole('checkbox', { name: 'Include watchlist assets' });
      expect(watchlist).toHaveAccessibleDescription(/The watchlist refers to the S&P 500/);
      expect(watchlist).not.toHaveAccessibleDescription(/then sells it/);
      await user.click(screen.getByRole('radio', { name: 'S&P MidCap 400' }));
      expect(watchlist).toHaveAccessibleDescription(
        /then sells it, because it uses the S&P MidCap 400 universe/,
      );
    });
  });

  it('defaults the benchmark to S&P 500 and sends the selected benchmark id', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // The benchmark selector defaults to S&P 500 (its SP500 catalog id).
    const select = await screen.findByLabelText('Benchmark');
    expect(select).toHaveValue('SP500');

    // Wait for the fetched catalog to populate its options, then switch to
    // another catalog benchmark — it is sent with the build request.
    await screen.findByRole('option', {
      name: 'Dow Jones Industrial Average',
    });
    await user.selectOptions(select, 'DJIA');
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ benchmark: 'DJIA' }),
    );
  });

  it('defaults the model to the configured default and sends the selected model id', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();

    renderWithClient(<BuildAIPortfolioCard />);

    // The model selector defaults to the configured default (GPT-6 Luna).
    const select = await screen.findByLabelText('Model');
    expect(select).toHaveValue('gpt-6-luna');

    // Wait for the fetched catalog to render its options, then switch to another
    // catalog model — it is sent with the build request.
    await screen.findByRole('option', { name: 'GPT-5.6 Luna' });
    await user.selectOptions(select, 'gpt-5.6-luna');
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({ model: 'gpt-5.6-luna' }),
    );
  });

  // ------------------------------------------------------- many-signals hint
  it('shows the soft many-signals hint only at three or more signals, live', async () => {
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();
    renderWithClient(<BuildAIPortfolioCard />);

    const toggles = [
      screen.getByRole('checkbox', { name: 'Use technical-indicator trend strategy' }),
      screen.getByRole('checkbox', { name: 'Use company fundamentals' }),
      screen.getByRole('checkbox', { name: 'Use price ML' }),
    ];
    await user.click(toggles[0]);
    await user.click(toggles[1]);
    expect(screen.queryByTestId('many-signals-hint')).not.toBeInTheDocument();

    await user.click(toggles[2]);
    expect(screen.getByTestId('many-signals-hint')).toHaveTextContent(
      '2–3 complementary signals usually work best',
    );

    await user.click(toggles[2]);
    expect(screen.queryByTestId('many-signals-hint')).not.toBeInTheDocument();
  });

  it('never blocks the build or changes the request when the hint shows', async () => {
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
    const user = userEvent.setup();
    renderWithClient(<BuildAIPortfolioCard />);

    for (const name of [
      'Use technical-indicator trend strategy',
      'Use company fundamentals',
      'Use price ML',
      'Use news sentiment',
    ]) {
      await user.click(screen.getByRole('checkbox', { name }));
    }
    expect(screen.getByTestId('many-signals-hint')).toBeInTheDocument();
    // Every toggle stays checked and enabled.
    for (const name of ['Use price ML', 'Use news sentiment']) {
      const box = screen.getByRole('checkbox', { name });
      expect(box).toBeChecked();
      expect(box).toBeEnabled();
    }

    await chooseCadence(user);
    const build = screen.getByRole('button', { name: 'Build portfolio' });
    expect(build).toBeEnabled();
    await user.click(build);

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        use_technical_indicators: true,
        use_fundamentals: true,
        use_price_ml: true,
        use_news_sentiment: true,
      }),
    );
  });
});

describe('BuildAIPortfolioCard savings plan', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedPost.mockResolvedValue({ data: { event_id: 'evt-1', status: 'queued' } });
    mockedGet.mockImplementation(routeGet(() => 'running'));
  });

  function planPanel() {
    return within(screen.getByRole('group', { name: 'Frequency' }));
  }

  it('is off by default and the build carries no plan', async () => {
    const user = userEvent.setup();
    renderWithClient(<BuildAIPortfolioCard />);

    expect(screen.getByRole('checkbox', { name: 'Add a savings plan' })).not.toBeChecked();
    expect(screen.queryByLabelText('Amount ($)')).not.toBeInTheDocument();

    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    const payload = mockedPost.mock.calls[0][1] as Record<string, unknown>;
    expect(payload).not.toHaveProperty('savings_plan');
  });

  it('explains that payments are invested at the next scheduled rebalance', () => {
    renderWithClient(<BuildAIPortfolioCard />);
    expect(
      screen.getByText(/invested at the portfolio.s next scheduled\s+rebalance/),
    ).toBeInTheDocument();
  });

  it('builds with a $50 monthly plan on day 1', async () => {
    const user = userEvent.setup();
    renderWithClient(<BuildAIPortfolioCard />);

    await user.click(screen.getByRole('checkbox', { name: 'Add a savings plan' }));
    await user.type(screen.getByLabelText('Amount ($)'), '50');
    await user.click(planPanel().getByRole('radio', { name: 'Monthly' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Day of month' }), '1');
    await chooseCadence(user);
    await user.click(screen.getByRole('button', { name: 'Build portfolio' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/ai-portfolio/build',
      expect.objectContaining({
        savings_plan: { amount: 50, frequency: 'monthly', day_of_month: 1 },
      }),
    );
  });

  it('shows the weekday picker after switching from Monthly to Weekly', async () => {
    const user = userEvent.setup();
    renderWithClient(<BuildAIPortfolioCard />);

    await user.click(screen.getByRole('checkbox', { name: 'Add a savings plan' }));
    expect(screen.getByRole('combobox', { name: 'Day of month' })).toBeInTheDocument();

    await user.click(planPanel().getByRole('radio', { name: 'Weekly' }));

    expect(screen.queryByRole('combobox', { name: 'Day of month' })).not.toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Weekday' })).toBeInTheDocument();
  });

  it('blocks the build while the plan amount is $0', async () => {
    const user = userEvent.setup();
    renderWithClient(<BuildAIPortfolioCard />);

    await chooseCadence(user);
    await user.click(screen.getByRole('checkbox', { name: 'Add a savings plan' }));
    await user.type(screen.getByLabelText('Amount ($)'), '0');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Day of month' }), '1');

    expect(screen.getByRole('button', { name: 'Build portfolio' })).toBeDisabled();

    // Turning the section off again lifts the block and sends no plan.
    await user.click(screen.getByRole('checkbox', { name: 'Add a savings plan' }));
    expect(screen.getByRole('button', { name: 'Build portfolio' })).toBeEnabled();
  });
});
