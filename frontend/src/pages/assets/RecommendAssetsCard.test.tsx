import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { MonthlyUpdateCard } from './MonthlyUpdateCard';
import { RecommendAssetsCard } from './RecommendAssetsCard';
import { apiClient } from '../../api/client';
import { CRYPTO, MIDCAP, SP500, UNIVERSES_URL } from '../../lib/universeFixtures';
import type {
  AdminSettings,
  AssetUniverse,
  ModelCatalogEntry,
  UniversePreview,
  UniverseState,
} from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedPut = vi.mocked(apiClient.put);

const MODELS: ModelCatalogEntry[] = [
  { id: 'gpt-5-mini', name: 'GPT-5 Mini', retired: true },
  { id: 'gpt-5.6-luna', name: 'GPT-5.6 Luna', retired: false },
  { id: 'claude-opus-5-5', name: 'Claude Opus 5.5', retired: false },
];

const TARGET_OFF: UniverseState = {
  universe: 'sp500',
  baseline_index: 'S&P 500',
  target_stocks: null,
  current_stocks: 131,
  last_update: null,
};
const PREVIEW: UniversePreview = {
  target_stocks: 130,
  current_stocks: 131,
  planned_stocks: 130,
  sectors: [],
  added: [],
  removed: [],
  moved: [],
};
const DISABLED_REASON =
  'The monthly update adds the stocks. Turn it off to get stocks recommended.';

/** Answers with the target `current()` of the S&P 500; the MidCap 400 has `midcapTarget`. */
function routeTargets(current: () => number | null, midcapTarget: number | null = null) {
  mockedGet.mockImplementation((url: string) => {
    if (url === UNIVERSES_URL) {
      const universes = [
        { ...SP500, target_stocks: current() },
        { ...MIDCAP, target_stocks: midcapTarget },
        CRYPTO,
      ];
      return Promise.resolve({ data: universes });
    }
    if (url === '/api/v1/universe/update') {
      return Promise.resolve({ data: { ...TARGET_OFF, target_stocks: current() } });
    }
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

/** Answers with the model catalog and `recommenderModel` as the model set in Admin. */
function routeModels(recommenderModel: string) {
  const adminSettings: AdminSettings = {
    recommender_model: recommenderModel,
    recommender_model_source: 'setting',
    recommender_model_retired: recommenderModel === 'gpt-5-mini',
    models: MODELS,
  };
  mockedGet.mockImplementation((url: string) =>
    url === '/api/v1/admin/settings' ? Promise.resolve({ data: adminSettings }) : routeGet(url),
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

  it('offers no choice of a category', () => {
    routeTargets(() => null);
    renderWithClient(<RecommendAssetsCard universe="sp500" />);

    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.queryByText(/categor/i)).not.toBeInTheDocument();
  });

  it.each([
    { configured: 'claude-opus-5-5', shown: 'claude-opus-5-5' },
    { configured: 'gpt-5-mini', shown: 'gpt-5.6-luna' },
  ])('shows and sends $shown when Admin is set to $configured', async ({ configured, shown }) => {
    routeModels(configured);
    mockedPost.mockResolvedValue({ data: { id: 1 } });
    renderWithClient(<RecommendAssetsCard universe="sp500" />);

    await waitFor(() => expect(screen.getByLabelText('AI model')).toHaveValue(shown));
    expect(screen.queryByRole('option', { name: 'GPT-5 Mini' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Recommend' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ model: shown }),
    );
  });

  it('sends the model the user picks', async () => {
    routeModels('gpt-5.6-luna');
    mockedPost.mockResolvedValue({ data: { id: 1 } });
    renderWithClient(<RecommendAssetsCard universe="sp500" />);
    await screen.findByRole('option', { name: 'Claude Opus 5.5' });

    await userEvent.selectOptions(screen.getByLabelText('AI model'), 'claude-opus-5-5');
    await userEvent.click(screen.getByRole('button', { name: 'Recommend' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ model: 'claude-opus-5-5' }),
    );
  });

  it('leaves the model to the server while the catalog is unavailable', async () => {
    mockedGet.mockResolvedValue({ data: null });
    mockedPost.mockResolvedValue({ data: { id: 1 } });
    renderWithClient(<RecommendAssetsCard universe="sp500" />);

    expect(screen.getByLabelText('AI model')).toHaveDisplayValue('Default model');
    await userEvent.click(screen.getByRole('button', { name: 'Recommend' }));

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ model: undefined }),
    );
  });

  it.each<AssetUniverse>(['sp500', 'sp_midcap_400', 'crypto'])(
    'requests a run for the shown %s universe',
    async (universe) => {
      routeTargets(() => null);
      mockedPost.mockResolvedValue({ data: { id: 1 } });
      renderWithClient(<RecommendAssetsCard universe={universe} />);
      await screen.findByRole('option', { name: 'GPT-5.6 Luna' });

      await userEvent.click(screen.getByRole('button', { name: 'Recommend' }));

      expect(mockedPost).toHaveBeenCalledWith('/api/v1/recommendations', {
        count: 5,
        model: 'gpt-5.6-luna',
        universe,
      });
    },
  );

  it('is disabled with the reason while the universe has a target', async () => {
    routeTargets(() => 130);
    renderWithClient(<RecommendAssetsCard universe="sp500" />);

    expect(await screen.findByText(DISABLED_REASON)).toBeInTheDocument();
    const button = screen.getByRole('button', { name: 'Recommend' });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(DISABLED_REASON);
    expect(screen.getByLabelText('AI model')).toBeDisabled();
  });

  it.each<{ readonly universe: AssetUniverse; readonly midcapTarget: number | null }>([
    { universe: 'sp_midcap_400', midcapTarget: null },
    { universe: 'crypto', midcapTarget: 100 },
  ])('stays available for $universe while the S&P 500 has a target', async (example) => {
    routeTargets(() => 130, example.midcapTarget);
    mockedPost.mockResolvedValue({ data: { id: 1 } });
    renderWithClient(<RecommendAssetsCard universe={example.universe} />);
    await screen.findByRole('option', { name: 'Claude Opus 5.5' });

    await userEvent.click(screen.getByRole('button', { name: 'Recommend' }));

    expect(screen.queryByText(DISABLED_REASON)).not.toBeInTheDocument();
    expect(mockedPost).toHaveBeenCalledWith(
      '/api/v1/recommendations',
      expect.objectContaining({ universe: example.universe }),
    );
  });

  it('is disabled once a target is saved, without a reload', async () => {
    let target: number | null = null;
    routeTargets(() => target);
    mockedPut.mockImplementation(() => {
      target = 130;
      return Promise.resolve({ data: { ...TARGET_OFF, target_stocks: target } });
    });
    renderBothCards();
    await userEvent.type(await screen.findByLabelText('Target number of stocks'), '130');
    expect(screen.getByRole('button', { name: 'Recommend' })).toBeEnabled();

    await userEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await screen.findByRole('heading', { name: 'Preview for 130 stocks' });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText(DISABLED_REASON)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Recommend' })).toBeDisabled();
  });

  it('is available again once the target is turned off', async () => {
    let target: number | null = 130;
    routeTargets(() => target);
    mockedPut.mockImplementation(() => {
      target = null;
      return Promise.resolve({ data: TARGET_OFF });
    });
    renderBothCards();
    await screen.findByText(DISABLED_REASON);

    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));

    await waitFor(() => expect(screen.getByRole('button', { name: 'Recommend' })).toBeEnabled());
    expect(screen.queryByText(DISABLED_REASON)).not.toBeInTheDocument();
  });
});
