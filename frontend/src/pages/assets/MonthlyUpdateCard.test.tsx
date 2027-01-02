import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError, AxiosHeaders } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import { MonthlyUpdateCard } from './MonthlyUpdateCard';
import { apiClient } from '../../api/client';
import type { Role } from '../../auth/roles';
import { CRYPTO, MIDCAP, SP500, UNIVERSES_URL } from '../../lib/universeFixtures';
import type {
  UniverseKey,
  UniversePreview,
  UniverseState,
  UniverseUpdate,
} from '../../types/api';

const signedIn = vi.hoisted(() => ({ isAdmin: true }));

vi.mock('../../auth/useRoles', () => ({
  useHasRole: (role: Role) => role !== 'admin' || signedIn.isAdmin,
}));
vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), put: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPut = vi.mocked(apiClient.put);

const PREVIEW_URL = '/api/v1/universe/update/preview';

const UPDATE: UniverseUpdate = {
  universe: 'sp500',
  id: 3,
  started_at: '2026-12-28T15:10:00Z',
  finished_at: '2026-12-28T15:12:00Z',
  status: 'succeeded',
  target_stocks: 130,
  added: [{ ticker: 'LIN', name: 'Linde', reason: 'Fills the sector.' }],
  removed: [{ ticker: 'AES', name: 'AES Corp', reason: 'Not in the S&P 500.' }],
  moved: [{ ticker: 'HOOD', name: 'Robinhood', reason: 'Joined the S&P 500.' }],
  error: null,
};

const OFF: UniverseState = {
  universe: 'sp500',
  baseline_index: 'S&P 500',
  target_stocks: null,
  current_stocks: 131,
  last_update: null,
};

const ON: UniverseState = {
  ...OFF,
  target_stocks: 130,
  current_stocks: 141,
  last_update: UPDATE,
};

const PREVIEW: UniversePreview = {
  target_stocks: 130,
  current_stocks: 131,
  planned_stocks: 141,
  sectors: [{ sector: 'Materials', share: 5, current: 3, planned: 5 }],
  added: [{ ticker: 'LIN', name: 'Linde', reason: 'Fills the sector.' }],
  removed: [
    {
      ticker: 'ASML',
      name: 'ASML Holding',
      reason: 'Not in the S&P 500.',
      asset_id: 7,
      portfolios: 2,
    },
    { ticker: 'AES', name: 'AES Corp', reason: 'Not in the S&P 500.', asset_id: 8, portfolios: 0 },
  ],
  moved: [
    {
      ticker: 'HOOD',
      name: 'Robinhood',
      reason: 'Joined the S&P 500.',
      asset_id: 9,
      portfolios: 3,
    },
  ],
};

function routeGet({
  state,
  loadPreview = () => Promise.resolve({ data: PREVIEW }),
}: {
  readonly state: UniverseState;
  readonly loadPreview?: () => Promise<{ data: UniversePreview }>;
}) {
  mockedGet.mockImplementation((url: string) => {
    if (url === UNIVERSES_URL) return Promise.resolve({ data: [SP500, MIDCAP, CRYPTO] });
    return url === PREVIEW_URL ? loadPreview() : Promise.resolve({ data: state });
  });
}

function renderCard(universe: UniverseKey = 'sp500') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MonthlyUpdateCard universe={universe} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function targetField() {
  return screen.findByLabelText('Target number of stocks');
}

function saveButton() {
  return screen.getByRole('button', { name: 'Save' });
}

async function openPreview(stocks: string) {
  await userEvent.type(await targetField(), stocks);
  await userEvent.click(screen.getByRole('button', { name: 'Preview' }));
}

beforeEach(() => {
  vi.clearAllMocks();
  signedIn.isAdmin = true;
});

describe('MonthlyUpdateCard', () => {
  it('shows the baseline index, the target and the last update', async () => {
    routeGet({ state: ON });
    renderCard();

    expect(await screen.findByText('S&P 500')).toBeInTheDocument();
    expect(screen.getByText(/Target: 130 stocks.*Current number: 141 stocks\./)).toBeInTheDocument();
    expect(
      screen.getByText('1 added, 1 removed, 1 moved from the watchlist.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Show details' })).toHaveAttribute(
      'href',
      '/runs/universe/3',
    );
  });

  it('shows the baseline index while the update is off', async () => {
    routeGet({ state: OFF });
    renderCard();

    expect(await screen.findByText('S&P 500')).toBeInTheDocument();
    expect(screen.getByText(/The monthly update is off\./)).toBeInTheDocument();
    expect(screen.getByText('The universe has not been updated yet.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Turn off' })).not.toBeInTheDocument();
  });

  it('explains why the number of stocks can differ from the target', async () => {
    routeGet({ state: ON });
    renderCard();

    expect(await screen.findByText(/about 10% above or below the target/)).toBeInTheDocument();
  });

  it('explains no difference while there is no target', async () => {
    routeGet({ state: OFF });
    renderCard();

    await screen.findByText(/The monthly update is off\./);
    expect(screen.queryByText(/above or below the target/)).not.toBeInTheDocument();
  });

  it('shows other users the state without a way to change it', async () => {
    signedIn.isAdmin = false;
    routeGet({ state: ON });
    renderCard();

    expect(await screen.findByText(/Target: 130 stocks/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Target number of stocks')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('shows why the last update failed', async () => {
    routeGet({
      state: {
        ...ON,
        last_update: {
          ...UPDATE,
          status: 'failed',
          added: [],
          removed: [],
          moved: [],
          error: 'The index list is too old.',
        },
      },
    });
    renderCard();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The update failed.');
    expect(alert).toHaveTextContent('The index list is too old.');
  });

  it('shows what the entered target would change', async () => {
    routeGet({ state: OFF });
    renderCard();
    await openPreview('130');

    expect(await screen.findByText(/from 131 to 141 stocks\./)).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith(PREVIEW_URL, {
      params: { target: 130, universe: 'sp500' },
      timeout: 60_000,
    });
    expect(screen.getByRole('row', { name: 'Materials 3 5 5' })).toBeInTheDocument();
    const removed = within(screen.getByRole('list', { name: 'To remove' }));
    expect(removed.getByText('Held by 2 portfolios')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'To add' })).getByText('LIN')).toBeVisible();
    const moved = within(screen.getByRole('list', { name: 'To move from the watchlist' }));
    expect(moved.getByText('HOOD')).toBeVisible();
    expect(moved.getByText('Held by 3 portfolios')).toBeVisible();
  });

  it('saves a target only after its preview was shown', async () => {
    routeGet({ state: OFF });
    mockedPut.mockResolvedValue({ data: ON });
    renderCard();

    await userEvent.type(await targetField(), '130');
    expect(saveButton()).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await screen.findByRole('heading', { name: 'Preview for 130 stocks' });
    await userEvent.click(saveButton());

    expect(mockedPut).toHaveBeenCalledWith('/api/v1/universe/target', {
      universe: 'sp500',
      stocks: 130,
    });
    expect(await screen.findByText(/Target: 130 stocks/)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /Preview for/ })).not.toBeInTheDocument();
  });

  it('needs a new preview after the number was changed', async () => {
    routeGet({ state: OFF });
    renderCard();
    await openPreview('13');
    expect(mockedGet).not.toHaveBeenCalledWith(PREVIEW_URL, expect.anything());

    await userEvent.type(await targetField(), '0');
    await userEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await screen.findByRole('heading', { name: 'Preview for 130 stocks' });
    await userEvent.clear(await targetField());
    await userEvent.type(await targetField(), '150');

    expect(saveButton()).toBeDisabled();
    expect(screen.queryByRole('heading', { name: /Preview for/ })).not.toBeInTheDocument();
  });

  it.each(['54', '401', '100.5'])('previews no target of %s', async (stocks) => {
    routeGet({ state: OFF });
    renderCard();

    await userEvent.type(await targetField(), stocks);

    expect(screen.getByText('Enter a whole number from 55 to 400.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Preview' })).toBeDisabled();
  });

  it('offers no preview for 350 stocks of the S&P MidCap 400', async () => {
    routeGet({
      state: { ...OFF, universe: 'sp_midcap_400', baseline_index: 'S&P MidCap 400' },
    });
    renderCard('sp_midcap_400');

    await userEvent.type(await targetField(), '350');

    expect(screen.getByText('Enter a whole number from 55 to 300.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Preview' })).toBeDisabled();
  });

  it('previews and saves the target of the shown universe', async () => {
    const midcapOff: UniverseState = { ...OFF, universe: 'sp_midcap_400' };
    routeGet({ state: midcapOff });
    mockedPut.mockResolvedValue({ data: { ...midcapOff, target_stocks: 130 } });
    renderCard('sp_midcap_400');
    await openPreview('130');
    await screen.findByRole('heading', { name: 'Preview for 130 stocks' });

    await userEvent.click(saveButton());

    expect(mockedGet).toHaveBeenCalledWith(PREVIEW_URL, {
      params: { target: 130, universe: 'sp_midcap_400' },
      timeout: 60_000,
    });
    expect(mockedPut).toHaveBeenCalledWith('/api/v1/universe/target', {
      universe: 'sp_midcap_400',
      stocks: 130,
    });
  });

  it('pins a stock with "Keep" and shows the preview without it', async () => {
    let preview = PREVIEW;
    routeGet({ state: OFF, loadPreview: () => Promise.resolve({ data: preview }) });
    mockedPut.mockImplementation(() => {
      preview = { ...PREVIEW, removed: PREVIEW.removed.slice(1) };
      return Promise.resolve({ data: { ticker: 'ASML', is_pinned: true } });
    });
    renderCard();
    await openPreview('130');

    await userEvent.click(await screen.findByRole('button', { name: 'Keep ASML' }));

    await waitFor(() => expect(screen.queryByText('ASML')).not.toBeInTheDocument());
    expect(screen.getByText('AES')).toBeInTheDocument();
    expect(mockedPut).toHaveBeenCalledWith('/api/v1/assets/7/pin', {
      universe: 'sp500',
      is_pinned: true,
    });
  });

  it('says which index list is unavailable and does not save', async () => {
    const config = { headers: new AxiosHeaders() };
    routeGet({
      state: OFF,
      loadPreview: () =>
        Promise.reject(
          new AxiosError('unavailable', 'ERR_BAD_RESPONSE', config, undefined, {
            status: 503,
            statusText: 'Service Unavailable',
            headers: {},
            config,
            data: { detail: 'The list of the SPY fund is unavailable.' },
          }),
        ),
    });
    renderCard();
    await openPreview('130');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The list of the SPY fund is unavailable.',
    );
    expect(saveButton()).toBeDisabled();
  });

  it('turns the update off without a preview', async () => {
    routeGet({ state: ON });
    mockedPut.mockResolvedValue({ data: OFF });
    renderCard();

    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));

    expect(mockedPut).toHaveBeenCalledWith('/api/v1/universe/target', {
      universe: 'sp500',
      stocks: null,
    });
    expect(await screen.findByText(/The monthly update is off\./)).toBeInTheDocument();
  });

  it('keeps the entered number and says so when saving fails', async () => {
    routeGet({ state: OFF });
    mockedPut.mockRejectedValue(new AxiosError('refused', 'ERR_NETWORK'));
    renderCard();
    await openPreview('130');
    await screen.findByRole('heading', { name: 'Preview for 130 stocks' });

    await userEvent.click(saveButton());

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not save the target.');
    expect(await targetField()).toHaveValue(130);
  });
});
