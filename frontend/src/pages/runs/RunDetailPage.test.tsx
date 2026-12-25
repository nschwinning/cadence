import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import type { ReactNode } from 'react';
import { RunDetailPage } from './RunDetailPage';
import { apiClient } from '../../api/client';
import type { AIPortfolioRunDetail } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

const detail: AIPortfolioRunDetail = {
  event: {
    id: 'evt-1',
    session_id: 's1',
    portfolio_id: 'p1',
    event_type: 'rebalance',
    status: 'succeeded',
    request_payload: null,
    result_payload: {
      evaluation_summary: 'Rotated toward higher-conviction names.',
      portfolio_health: 'Healthy and well diversified.',
      target_allocations: [
        {
          ticker: 'AAPL',
          company_name: 'Apple Inc.',
          allocation_pct: 0.6,
          investment_thesis: 'Durable franchise.',
          confidence: 0.9,
        },
      ],
    },
    actions_taken: [
      {
        ticker: 'AAPL',
        side: 'buy',
        shares: 10,
        price: 190,
        executed: true,
        reason: 'Bought 10 units',
      },
      {
        ticker: 'NVDA',
        side: 'long',
        shares: 0,
        price: 950,
        executed: false,
        reason: 'Allocation $500 too small for price $950.00',
      },
    ],
    research: [
      { query: 'apple earnings 2026', results: { organic_results: [] }, error: null },
    ],
    trend_context: {
      dropped_candidates: [{ ticker: 'XOM', reason: 'no snapshot' }],
      candidates: [
        { ticker: 'AAPL', indicators: { close_sma200: 1.12, rsi_14: 61.2 } },
      ],
      holdings: [
        {
          ticker: 'MSFT',
          indicators: { rsi_14: 72.0 },
          reversal_flags: { rsi_rollover: true, macd_hist_rollover: false },
        },
      ],
    },
    error: null,
    duration_ms: 1200,
    model: 'gpt-5.6-luna',
    created_at: '2026-09-14T00:00:00Z',
    updated_at: '2026-09-14T00:00:00Z',
  },
  trades: [
    {
      id: 'trade-1',
      session_id: 's1',
      ai_portfolio_event_id: 'evt-1',
      ticker: 'AAPL',
      side: 'buy',
      quantity: 10,
      price: 190,
      notional: 1900,
      signal_type: 'entry',
      executed_at: '2026-09-14T09:30:00Z',
      order_id: 'ord-1',
      order_status: 'filled',
      filled_price: 190,
      filled_at: '2026-09-14T09:30:01Z',
    },
  ],
  closed_positions: [
    {
      id: 'pos-1',
      session_id: 's1',
      ai_portfolio_event_id: 'evt-1',
      ticker: 'TSLA',
      quantity: 5,
      entry_price: 200,
      exit_price: 220,
      entry_date: '2026-09-01T00:00:00Z',
      exit_date: '2026-09-14T00:00:00Z',
      realized_pnl: 100,
      return_pct: 0.1,
      holding_days: 13,
    },
  ],
  rebalance_prompt_version: 3,
  rules_based: false,
};

function renderPage(ui: ReactNode, path = '/runs/evt-1') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/runs/:id" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('RunDetailPage', () => {
  it('renders the run reasoning, research, trades, and closed positions', async () => {
    mockedGet.mockResolvedValue({ data: detail });

    renderPage(<RunDetailPage />);

    // Reasoning (rebalance shape).
    expect(
      await screen.findByText('Rotated toward higher-conviction names.'),
    ).toBeInTheDocument();
    expect(screen.getByText('Healthy and well diversified.')).toBeInTheDocument();
    expect(screen.getByText('Durable franchise.')).toBeInTheDocument();

    // Research transcript.
    expect(screen.getByText('apple earnings 2026')).toBeInTheDocument();

    // Opening trade (AAPL also appears in the allocations table) + closed position.
    expect(screen.getAllByRole('link', { name: 'AAPL' }).length).toBeGreaterThan(
      0,
    );
    expect(screen.getByRole('link', { name: 'TSLA' })).toBeInTheDocument();
    // Section headings present.
    expect(screen.getByText('Opening trades')).toBeInTheDocument();
    expect(screen.getByText('Closed positions')).toBeInTheDocument();

    // Skipped orders surface the non-executed ticker and its reason.
    expect(screen.getByText('Skipped / not executed')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'NVDA' })).toBeInTheDocument();
    expect(
      screen.getByText('Allocation $500 too small for price $950.00'),
    ).toBeInTheDocument();

    // The frozen rebalance-prompt version used for this run.
    expect(screen.getByText('Prompt version')).toBeInTheDocument();
    expect(screen.getByText('v3')).toBeInTheDocument();

    // The AI model that produced this run.
    expect(screen.getByText('Model')).toBeInTheDocument();
    expect(screen.getByText('gpt-5.6-luna')).toBeInTheDocument();

    // Trend-decision context: dropped candidate + reason, and reversal flags.
    expect(screen.getByText('Trend decision')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'XOM' })).toBeInTheDocument();
    expect(screen.getByText('no snapshot')).toBeInTheDocument();
    expect(screen.getByText('rsi_rollover')).toBeInTheDocument();
  });

  it('omits the trend-decision section when the run recorded none', async () => {
    mockedGet.mockResolvedValue({
      data: { ...detail, event: { ...detail.event, trend_context: null } },
    });

    renderPage(<RunDetailPage />);

    // Wait for the page to render, then confirm the section is absent.
    expect(
      await screen.findByText('Rotated toward higher-conviction names.'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Trend decision')).not.toBeInTheDocument();
  });

  it('lists the orders held back by churn control with their rule', async () => {
    mockedGet.mockResolvedValue({
      data: {
        ...detail,
        event: {
          ...detail.event,
          churn_holds: [
            { ticker: 'META', side: 'sell', rule: 'min_holding_period', notional: 1200 },
            { ticker: 'AMZN', side: 'buy', rule: 'drift_band', notional: 85.5 },
          ],
        },
      },
    });

    renderPage(<RunDetailPage />);

    expect(await screen.findByText('Held by churn control')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'META' })).toBeInTheDocument();
    expect(screen.getByText('Minimum holding period')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'AMZN' })).toBeInTheDocument();
    expect(screen.getByText('Drift band')).toBeInTheDocument();
    expect(screen.getByText('$1,200.00')).toBeInTheDocument();
  });

  it('omits the churn-control section when nothing was held back', async () => {
    mockedGet.mockResolvedValue({
      data: { ...detail, event: { ...detail.event, churn_holds: null } },
    });

    renderPage(<RunDetailPage />);

    expect(
      await screen.findByText('Rotated toward higher-conviction names.'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Held by churn control')).not.toBeInTheDocument();
  });

  it('shows no rules decision for an AI run', async () => {
    mockedGet.mockResolvedValue({ data: detail });

    renderPage(<RunDetailPage />);

    expect(await screen.findByText('Reasoning')).toBeInTheDocument();
    expect(screen.queryByText('Decision by the rules')).not.toBeInTheDocument();
  });

  it('surfaces an error when the run cannot be loaded', async () => {
    mockedGet.mockRejectedValue(new Error('not found'));

    renderPage(<RunDetailPage />);

    expect(await screen.findByText('Could not load run')).toBeInTheDocument();
  });
});

const PASSED_CONDITIONS = [
  { key: 'close_above_sma200', passed: true, value: 120.5, reference: 100.25 },
  { key: 'sma50_above_sma200', passed: true, value: 110, reference: 100.25 },
  { key: 'sma200_not_falling', passed: true, value: 0.012, reference: 0 },
  { key: 'macd_histogram_positive', passed: true, value: 0.42, reference: 0 },
  { key: 'rsi_above_50', passed: true, value: 61.3, reference: 50 },
  { key: 'above_close_120_days_ago', passed: true, value: 0.18, reference: 0 },
];

const RULES_PAYLOAD = {
  rule_version: 'with_indicators',
  decision_day: '2026-02-27',
  positions: 5,
  rank_limit: 10,
  eligible_stocks: 13,
  ranked_stocks: 12,
  stocks: [
    {
      ticker: 'NVDA',
      rank: 1,
      score: 0.523,
      weight: 0.2,
      trend_passed: true,
      confirmation_passed: true,
      conditions: PASSED_CONDITIONS,
      action: 'bought',
      reason: 'both checks passed; rank 1',
    },
    {
      ticker: 'MSFT',
      rank: 2,
      score: 0.31,
      weight: 0.2,
      trend_passed: true,
      confirmation_passed: false,
      conditions: PASSED_CONDITIONS,
      action: 'kept',
      reason: 'still qualifies; rank 2, limit 10',
    },
    {
      ticker: 'XOM',
      rank: 3,
      score: 0.25,
      weight: 0,
      trend_passed: false,
      confirmation_passed: false,
      conditions: [{ key: 'close_above_sma200', passed: false, value: 50, reference: 90.1 }],
      action: 'sold',
      reason: 'close 50.00 is not above SMA200 90.10; rank 3, limit 10',
    },
    {
      ticker: 'KO',
      rank: 4,
      score: 0.1,
      weight: 0,
      trend_passed: false,
      confirmation_passed: true,
      conditions: PASSED_CONDITIONS,
      action: null,
      reason: null,
    },
  ],
};

const rulesDetail: AIPortfolioRunDetail = {
  ...detail,
  event: {
    ...detail.event,
    result_payload: RULES_PAYLOAD,
    actions_taken: [],
    research: null,
    trend_context: null,
    model: null,
  },
  trades: [],
  closed_positions: [],
  rebalance_prompt_version: null,
  rules_based: true,
};

/** The row of a stock in the table of decisions. */
async function decisionRow(ticker: string): Promise<HTMLElement> {
  const [decisions] = await screen.findAllByRole('table');
  return within(decisions).getByRole('row', { name: new RegExp(`^${ticker} `) });
}

describe('RunDetailPage for a rules-based rebalance', () => {
  it('shows a bought stock with rank, weight, indicator values and reason', async () => {
    mockedGet.mockResolvedValue({ data: rulesDetail });

    renderPage(<RunDetailPage />);

    const row = await decisionRow('NVDA');
    expect(within(row).getByText('Bought')).toBeInTheDocument();
    expect(within(row).getByRole('cell', { name: '1' })).toBeInTheDocument();
    expect(within(row).getByText('20.0%')).toBeInTheDocument();
    expect(within(row).getByText('Close 120.50, SMA200 100.25')).toBeInTheDocument();
    expect(within(row).getByText('RSI 61.30')).toBeInTheDocument();
    expect(within(row).getByText('Close over 120 days: 18.00%')).toBeInTheDocument();
    expect(within(row).getAllByRole('img', { name: 'Passed' })).toHaveLength(6);
    expect(within(row).getByText('both checks passed; rank 1')).toBeInTheDocument();
  });

  it('shows a kept stock with its reason', async () => {
    mockedGet.mockResolvedValue({ data: rulesDetail });

    renderPage(<RunDetailPage />);

    const row = await decisionRow('MSFT');
    expect(within(row).getByText('Kept')).toBeInTheDocument();
    expect(within(row).getByText('still qualifies; rank 2, limit 10')).toBeInTheDocument();
  });

  it('shows a sold stock with the failed indicator', async () => {
    mockedGet.mockResolvedValue({ data: rulesDetail });

    renderPage(<RunDetailPage />);

    const row = await decisionRow('XOM');
    expect(within(row).getByText('Sold')).toBeInTheDocument();
    expect(within(row).getByRole('img', { name: 'Not passed' })).toBeInTheDocument();
    expect(within(row).getByText('Close 50.00, SMA200 90.10')).toBeInTheDocument();
  });

  it('lists stocks that were not chosen in the ranking only', async () => {
    mockedGet.mockResolvedValue({ data: rulesDetail });

    renderPage(<RunDetailPage />);

    const ranking = await screen.findByRole('table', { name: 'Ranking', hidden: true });
    expect(within(ranking).getByText('KO')).toBeInTheDocument();
    expect(within(ranking).getByText('52.3%')).toBeInTheDocument();
    expect(screen.getAllByText('KO')).toHaveLength(1);
  });

  it('marks a sale that churn control held back', async () => {
    mockedGet.mockResolvedValue({
      data: {
        ...rulesDetail,
        event: {
          ...rulesDetail.event,
          churn_holds: [
            { ticker: 'XOM', side: 'sell', rule: 'min_holding_period', notional: 900 },
          ],
        },
      },
    });

    renderPage(<RunDetailPage />);

    expect(within(await decisionRow('XOM')).getByText('Sale held back')).toBeInTheDocument();
  });

  it('marks a purchase that was not executed', async () => {
    mockedGet.mockResolvedValue({
      data: {
        ...rulesDetail,
        event: {
          ...rulesDetail.event,
          actions_taken: [
            { ticker: 'NVDA', side: 'long', shares: 0, price: 950, executed: false, reason: 'x' },
          ],
        },
      },
    });

    renderPage(<RunDetailPage />);

    const row = await decisionRow('NVDA');
    expect(within(row).getByText('Purchase not executed')).toBeInTheDocument();
  });

  it('says that the version without indicators does not use them', async () => {
    mockedGet.mockResolvedValue({
      data: {
        ...rulesDetail,
        event: {
          ...rulesDetail.event,
          result_payload: { ...RULES_PAYLOAD, rule_version: 'without_indicators' },
        },
      },
    });

    renderPage(<RunDetailPage />);

    expect(await screen.findByText('Without indicators')).toBeInTheDocument();
    expect(screen.getByText(/shown for information only/)).toBeInTheDocument();
  });

  it('shows a failed run without any AI parts', async () => {
    mockedGet.mockResolvedValue({
      data: {
        ...rulesDetail,
        event: {
          ...rulesDetail.event,
          status: 'failed',
          result_payload: null,
          error: 'Only 9 of 12 eligible stocks have enough prices up to 2026-02-27',
        },
      },
    });

    renderPage(<RunDetailPage />);

    expect(await screen.findByText('No decision recorded for this run.')).toBeInTheDocument();
    expect(screen.getByText(/Only 9 of 12 eligible stocks/)).toBeInTheDocument();
    for (const aiPart of ['Reasoning', 'Research', 'Prompt version', 'Model']) {
      expect(screen.queryByText(aiPart)).not.toBeInTheDocument();
    }
  });

  it('says so when the recorded decision cannot be read', async () => {
    mockedGet.mockResolvedValue({
      data: {
        ...rulesDetail,
        event: { ...rulesDetail.event, result_payload: { rule_version: 'other' } },
      },
    });

    renderPage(<RunDetailPage />);

    expect(
      await screen.findByText('The recorded decision could not be read.'),
    ).toBeInTheDocument();
  });
});
