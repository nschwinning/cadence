import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import { WeeklyUpdateCard } from './WeeklyUpdateCard';
import { apiClient } from '../../api/client';
import type { Role } from '../../auth/roles';
import type { WatchlistState, WatchlistUpdate } from '../../types/api';

const signedIn = vi.hoisted(() => ({ isAdmin: true }));

vi.mock('../../auth/useRoles', () => ({
  useHasRole: (role: Role) => role !== 'admin' || signedIn.isAdmin,
}));
vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), put: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPut = vi.mocked(apiClient.put);

const UPDATE: WatchlistUpdate = {
  id: 1,
  started_at: '2026-12-28T15:30:00Z',
  finished_at: '2026-12-28T15:32:00Z',
  status: 'succeeded',
  target_size: 14,
  added: [
    { ticker: 'NEW', name: 'New Corp', reason: 'Fast growth.' },
    { ticker: 'NEXT', name: 'Next Corp', reason: 'New market.' },
  ],
  removed: [{ ticker: 'OLD', name: 'Old Corp', reason: 'Growth has stalled.' }],
  error: null,
};

const OFF: WatchlistState = {
  target_percent: null,
  target_size: null,
  current_size: 18,
  universe_size: 135,
  last_update: null,
};

const ON: WatchlistState = {
  ...OFF,
  target_percent: 10,
  target_size: 14,
  current_size: 14,
  last_update: UPDATE,
};

function renderCard(state: WatchlistState) {
  mockedGet.mockResolvedValue({ data: state });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <WeeklyUpdateCard />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function targetField() {
  return screen.findByLabelText('Target size in % of the S&P 500 universe');
}

beforeEach(() => {
  vi.clearAllMocks();
  signedIn.isAdmin = true;
});

describe('WeeklyUpdateCard', () => {
  it('shows the target, the current size and the last update with its numbers', async () => {
    renderCard(ON);

    expect(
      await screen.findByText(
        'Target: 14 stocks, 10% of the S&P 500 universe. Current size: 14 stocks.',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(`Last update: ${new Date(UPDATE.started_at).toLocaleString()}`),
    ).toBeInTheDocument();
    expect(screen.getByText('2 added, 1 removed.')).toBeInTheDocument();
  });

  it('links to the details of the last update', async () => {
    renderCard(ON);

    expect(await screen.findByRole('link', { name: 'Show details' })).toHaveAttribute(
      'href',
      '/runs/watchlist/1',
    );
  });

  it('says that an update of the S&P 500 universe is followed by a watchlist update', async () => {
    signedIn.isAdmin = false;
    renderCard(ON);

    expect(
      await screen.findByText(/also updated after each monthly update of the S&P 500 universe/),
    ).toBeInTheDocument();
  });

  it('says that the update is off when no target is set', async () => {
    renderCard(OFF);

    expect(await screen.findByText(/The weekly update is off\./)).toBeInTheDocument();
    expect(screen.queryByText(/also updated after each monthly update/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Turn off' })).not.toBeInTheDocument();
  });

  it.each([
    { percent: '10', universe: 135, meaning: '10% of the 135 stocks in the S&P 500 universe means 14 stocks.' },
    { percent: '9', universe: 135, meaning: '9% of the 135 stocks in the S&P 500 universe means 12 stocks.' },
    { percent: '1', universe: 12, meaning: '1% of the 12 stocks in the S&P 500 universe means 1 stock.' },
  ])('shows that $percent% of $universe is a number of stocks', async (example) => {
    renderCard({ ...OFF, universe_size: example.universe });

    await userEvent.type(await targetField(), example.percent);

    expect(screen.getByText(example.meaning)).toBeInTheDocument();
  });

  it('says before saving that portfolios sell removed stocks right away', async () => {
    renderCard(OFF);

    expect(
      await screen.findByText(/Portfolios sell removed stocks right away/),
    ).toBeInTheDocument();
    expect(mockedPut).not.toHaveBeenCalled();
  });

  it('saves the entered target', async () => {
    renderCard(OFF);
    mockedPut.mockResolvedValue({ data: ON });

    await userEvent.type(await targetField(), '10');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(mockedPut).toHaveBeenCalledWith('/api/v1/watchlist/target', { percent: 10 });
    expect(await screen.findByText(/10% of the S&P 500 universe\./)).toBeInTheDocument();
  });

  it('turns the update off', async () => {
    renderCard(ON);
    mockedPut.mockResolvedValue({ data: OFF });

    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));

    expect(mockedPut).toHaveBeenCalledWith('/api/v1/watchlist/target', { percent: null });
    expect(await screen.findByText(/The weekly update is off\./)).toBeInTheDocument();
  });

  it.each(['0', '51', '2.5'])('does not save %s percent', async (percent) => {
    renderCard(OFF);

    await userEvent.type(await targetField(), percent);

    expect(screen.getByText('Enter a whole number from 1 to 50.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('keeps the entered target and says so when saving fails', async () => {
    renderCard(OFF);
    mockedPut.mockRejectedValue(new AxiosError('refused', 'ERR_NETWORK'));

    await userEvent.type(await targetField(), '10');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not save the target.');
    expect(await targetField()).toHaveValue(10);
  });

  it('shows other users the target and the update without a way to change it', async () => {
    signedIn.isAdmin = false;
    renderCard(ON);

    expect(await screen.findByText(/10% of the S&P 500 universe\./)).toBeInTheDocument();
    expect(screen.getByText('2 added, 1 removed.')).toBeInTheDocument();
    expect(screen.queryByLabelText(/Target size/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('shows why the last update failed', async () => {
    renderCard({
      ...ON,
      last_update: {
        ...UPDATE,
        status: 'failed',
        added: [],
        removed: [],
        error: 'The AI did not answer.',
      },
    });

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The update failed.');
    expect(alert).toHaveTextContent('The AI did not answer.');
  });

  it('says when an update changed nothing', async () => {
    renderCard({ ...ON, last_update: { ...UPDATE, added: [], removed: [] } });

    expect(await screen.findByText('No stock was added or removed.')).toBeInTheDocument();
  });
});
