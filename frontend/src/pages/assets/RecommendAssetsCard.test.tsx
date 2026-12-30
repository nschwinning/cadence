import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { AxiosRequestConfig } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { MonthlyUpdateCard } from './MonthlyUpdateCard';
import { RecommendAssetsCard } from './RecommendAssetsCard';
import { apiClient } from '../../api/client';
import { MIDCAP, SP500, UNIVERSES_URL } from '../../lib/universeFixtures';
import type { UniversePreview, UniverseState } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedPut = vi.mocked(apiClient.put);

const MODELS = [
  { id: 'gpt-5-mini', name: 'GPT-5 Mini' },
  { id: 'gpt-5.6-luna', name: 'GPT-5.6 Luna' },
  { id: 'claude-opus-5-5', name: 'Claude Opus 5.5' },
];

const TARGET_OFF: UniverseState = {
  universe: 'sp500',
  baseline_index: 'S&P 500',
  target_stocks: null,
  current_stocks: 131,
  last_update: null,
};
const TARGET_SET: UniverseState = { ...TARGET_OFF, target_stocks: 130 };
const PREVIEW: UniversePreview = {
  target_stocks: 130,
  current_stocks: 131,
  planned_stocks: 130,
  sectors: [],
  added: [],
  removed: [],
  moved: [],
};
const STOCK_DISABLED =
  'The monthly update adds the stocks. Turn it off to get stocks recommended.';

function routeWithUniverse(state: UniverseState) {
  mockedGet.mockImplementation((url: string) => {
    if (url === UNIVERSES_URL) return Promise.resolve({ data: [SP500, MIDCAP] });
    if (url === '/api/v1/universe/update') return Promise.resolve({ data: state });
    if (url === '/api/v1/universe/update/preview') return Promise.resolve({ data: PREVIEW });
    return routeGet(url);
  });
}

function renderBothCards() {
  renderWithClient(
    <MemoryRouter>
      <MonthlyUpdateCard universe="sp500" />
      <RecommendAssetsCard universe="sp500" />
    </MemoryRouter>,
  );
}

/** Route the model-catalog GET; anything else resolves empty. */
function routeGet(url: string) {
  if (url.endsWith('/paper-trading/models')) {
    return Promise.resolve({ data: MODELS });
  }
  return Promise.resolve({ data: null });
}

function renderWithClient(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
}

describe('RecommendAssetsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('offers only stock and crypto as category choices', () => {
    renderWithClient(<RecommendAssetsCard universe="sp500" />);

    const chips = screen.getAllByRole('checkbox');
    const labels = chips.map((chip) => chip.textContent?.trim());

    expect(labels).toEqual(['Stock', 'Crypto']);
    expect(labels).not.toContain('ETF');
    expect(labels).not.toContain('Fund');
    expect(labels).not.toContain('Other');
  });

  it('defaults the model to the configured default and submits the selected model', async () => {
    mockedGet.mockImplementation(routeGet);
    mockedPost.mockResolvedValue({ data: { id: 1 } });
    const user = userEvent.setup();

    renderWithClient(<RecommendAssetsCard universe="sp500" />);

    // The selector defaults to the configured default recommender model.
    const select = await screen.findByLabelText('AI model');
    expect(select).toHaveValue('gpt-5-mini');

    // Pick a category (required to submit), wait for the fetched catalog, then
    // switch models and submit — the chosen model id is sent with the request.
    await user.click(screen.getByRole('checkbox', { name: 'Stock' }));
    await screen.findByRole('option', { name: 'Claude Opus 5.5' });
    await user.selectOptions(select, 'claude-opus-5-5');
    await user.click(screen.getByRole('button', { name: 'Recommend' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ model: 'claude-opus-5-5' }),
    );
  });

  it('recommends only crypto while a universe target is set', async () => {
    routeWithUniverse(TARGET_SET);
    mockedPost.mockResolvedValue({ data: { id: 1 } });
    renderWithClient(<RecommendAssetsCard universe="sp500" />);

    expect(await screen.findByText(STOCK_DISABLED)).toBeInTheDocument();
    const stock = screen.getByRole('checkbox', { name: 'Stock' });
    expect(stock).toBeDisabled();
    expect(stock).toHaveAccessibleDescription(STOCK_DISABLED);
    await userEvent.click(screen.getByRole('checkbox', { name: 'Crypto' }));
    await userEvent.click(screen.getByRole('button', { name: 'Recommend' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ categories: ['crypto'] }),
    );
  });

  it('adds stocks to a universe without a target while the S&P 500 has one', async () => {
    mockedGet.mockImplementation((url: string, config?: AxiosRequestConfig) => {
      if (url !== '/api/v1/universe/update') return routeGet(url);
      return Promise.resolve({
        data:
          config?.params?.universe === 'sp500'
            ? TARGET_SET
            : { ...TARGET_OFF, universe: 'sp_midcap_400' },
      });
    });
    mockedPost.mockResolvedValue({ data: { id: 1 } });
    renderWithClient(<RecommendAssetsCard universe="sp_midcap_400" />);

    await userEvent.click(await screen.findByRole('checkbox', { name: 'Stock' }));
    await userEvent.click(screen.getByRole('button', { name: 'Recommend' }));

    expect(screen.queryByText(STOCK_DISABLED)).not.toBeInTheDocument();
    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ categories: ['stock'], universe: 'sp_midcap_400' }),
    );
  });

  it('drops an already selected stock category once a target is saved', async () => {
    routeWithUniverse(TARGET_OFF);
    mockedPut.mockResolvedValue({ data: TARGET_SET });
    renderBothCards();
    await userEvent.type(await screen.findByLabelText('Target number of stocks'), '130');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Stock' }));
    expect(screen.getByRole('button', { name: 'Recommend' })).toBeEnabled();

    await userEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await screen.findByRole('heading', { name: 'Preview for 130 stocks' });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText(STOCK_DISABLED)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Stock' })).not.toBeChecked();
    expect(screen.getByRole('button', { name: 'Recommend' })).toBeDisabled();
  });

  it('offers stocks again once the target is turned off', async () => {
    routeWithUniverse(TARGET_SET);
    mockedPut.mockResolvedValue({ data: TARGET_OFF });
    renderBothCards();
    await screen.findByText(STOCK_DISABLED);

    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));

    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'Stock' })).toBeEnabled());
    expect(screen.queryByText(STOCK_DISABLED)).not.toBeInTheDocument();
  });
});
