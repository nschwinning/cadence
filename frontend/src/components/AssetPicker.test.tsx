import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';
import { AssetPicker } from './AssetPicker';
import { apiClient } from '../api/client';
import {
  CRYPTO,
  listEntry,
  MIDCAP,
  SMALLCAP,
  SP500,
  UNIVERSES_URL,
} from '../lib/universeFixtures';
import type { Asset, UniverseKey } from '../types/api';

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

function asset(id: number, ticker: string, name: string): Asset {
  return {
    id,
    ticker,
    name,
    alpaca_symbol: ticker,
    category: 'stock',
    sector: 'technology',
    exchange: 'NASDAQ',
    currency: 'USD',
    lists: [listEntry('sp500')],
    market_cap_usd: null,
    avg_daily_turnover_usd: null,
    history_years: null,
    is_eligible: true,
    criteria_results: [],
    created_at: '2026-01-01T00:00:00Z',
    fundamentals: null,
  };
}

/** Route /api/v1/assets to a search-aware result set (AAPL/MSFT, nothing for others). */
function routeAssets(
  all: readonly Asset[] = [asset(1, 'AAPL', 'Apple'), asset(2, 'MSFT', 'Microsoft')],
) {
  mockedGet.mockImplementation((url, config) => {
    if (url === UNIVERSES_URL) return Promise.resolve({ data: [SP500, MIDCAP, SMALLCAP, CRYPTO] });
    const params = (config?.params ?? {}) as { search?: string };
    const search = (params.search ?? '').toUpperCase();
    const items = all.filter((a) => a.ticker.includes(search) || search === '');
    return Promise.resolve({ data: { items, total: items.length } });
  });
}

/** Stateful harness exposing the picker's current selection as text. */
function Harness() {
  const [selected, setSelected] = useState<string[]>([]);
  const [whole, setWhole] = useState<UniverseKey | null>(null);
  return (
    <>
      <AssetPicker
        selected={selected}
        onChange={setSelected}
        wholeUniverse={whole}
        onWholeUniverseChange={setWhole}
      />
      <output data-testid="selected">{selected.join(',')}</output>
      <output data-testid="whole">{String(whole)}</output>
    </>
  );
}

function renderPicker() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <Harness />
    </QueryClientProvider>,
  );
}

describe('AssetPicker', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    routeAssets();
  });

  it('shows typeahead results for a search term', async () => {
    const user = userEvent.setup();
    renderPicker();

    await user.type(
      screen.getByRole('combobox', { name: 'Search universe equities' }),
      'AAPL',
    );

    expect(
      await screen.findByRole('button', { name: /AAPL/ }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/assets',
        expect.objectContaining({
          params: expect.objectContaining({
            search: 'AAPL',
            category: ['stock'],
            list: ['sp500', 'sp_midcap_400', 'sp_smallcap_600'],
          }),
        }),
      );
    });
  });

  it('multi-selects tickers and removes the chosen one from results', async () => {
    const user = userEvent.setup();
    renderPicker();

    const box = screen.getByRole('combobox', { name: 'Search universe equities' });
    await user.type(box, 'A');
    await user.click(await screen.findByRole('button', { name: /AAPL/ }));
    expect(screen.getByTestId('selected')).toHaveTextContent('AAPL');

    await user.type(box, 'M');
    await user.click(await screen.findByRole('button', { name: /MSFT/ }));
    expect(screen.getByTestId('selected')).toHaveTextContent('AAPL,MSFT');
  });

  it('does not offer a stock that is being removed from the universe', async () => {
    const user = userEvent.setup();
    routeAssets([
      asset(1, 'AAPL', 'Apple'),
      {
        ...asset(2, 'AAL', 'American Airlines'),
        lists: [listEntry('sp500', { removal_requested_at: '2026-12-01T15:15:00Z' })],
      },
    ]);
    renderPicker();

    await user.type(
      screen.getByRole('combobox', { name: 'Search universe equities' }),
      'AA',
    );

    expect(await screen.findByRole('button', { name: /AAPL/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /AAL\b/ })).not.toBeInTheDocument();
  });

  it('offers a stock of several universes once and names the universes it stays in', async () => {
    const user = userEvent.setup();
    routeAssets([
      {
        ...asset(1, 'AAPL', 'Apple'),
        lists: [listEntry('sp500'), listEntry('sp_midcap_400')],
      },
      {
        ...asset(2, 'AAL', 'American Airlines'),
        lists: [
          listEntry('sp500', { removal_requested_at: '2026-12-01T15:15:00Z' }),
          listEntry('sp_midcap_400'),
        ],
      },
    ]);
    renderPicker();

    await user.type(screen.getByRole('combobox', { name: 'Search universe equities' }), 'AA');

    expect(await screen.findByRole('button', { name: /AAPL/ })).toHaveTextContent(
      'S&P 500, S&P MidCap 400',
    );
    expect(screen.getByRole('button', { name: /AAL\b/ })).toHaveTextContent(
      /American AirlinesS&P MidCap 400$/,
    );
    expect(screen.getAllByRole('option')).toHaveLength(2);
  });

  it('selects the whole universe and hides the individual picker', async () => {
    const user = userEvent.setup();
    renderPicker();

    await user.click(
      screen.getByLabelText('Trade all eligible stocks of one universe'),
    );

    const universe = screen.getByRole('combobox', { name: 'Universe' });
    expect(universe).toHaveDisplayValue('S&P 500 (129 eligible stocks)');
    expect(
      within(universe)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual([
      'S&P 500 (129 eligible stocks)',
      'S&P MidCap 400 (55 eligible stocks)',
      'S&P SmallCap 600 (147 eligible stocks)',
    ]);
    expect(within(universe).queryByRole('option', { name: /Crypto/ })).not.toBeInTheDocument();
    await user.selectOptions(universe, 'sp_midcap_400');
    expect(universe).toHaveDisplayValue('S&P MidCap 400 (55 eligible stocks)');
    expect(screen.getByTestId('whole')).toHaveTextContent('sp_midcap_400');
    expect(
      screen.queryByRole('combobox', { name: 'Search universe equities' }),
    ).not.toBeInTheDocument();
  });

  it('offers no option to submit a non-universe string', async () => {
    const user = userEvent.setup();
    renderPicker();

    await user.type(
      screen.getByRole('combobox', { name: 'Search universe equities' }),
      'NOTREAL',
    );

    expect(
      await screen.findByText('No eligible universe equities match.'),
    ).toBeInTheDocument();
    // No clickable option is offered for an unmatched free-text string.
    expect(screen.queryByRole('button', { name: /NOTREAL/ })).toBeNull();
    expect(screen.queryByRole('option')).toBeNull();
    expect(screen.getByTestId('selected')).toHaveTextContent('');
  });
});
