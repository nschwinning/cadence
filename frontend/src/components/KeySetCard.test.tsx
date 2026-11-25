import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import axios from 'axios';
import { KeySetCard } from './KeySetCard';
import { apiClient } from '../api/client';
import type { CredentialEntry, CredentialProvider } from '../types/api';

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPut = vi.mocked(apiClient.put);

function entry(provider: CredentialProvider, overrides: Partial<CredentialEntry> = {}) {
  return {
    provider,
    is_set: false,
    hint: null,
    search_provider: null,
    verify_status: null,
    verified_at: null,
    updated_at: null,
    ...overrides,
  };
}

const ENTRIES: CredentialEntry[] = [
  entry('alpaca'),
  entry('openai', {
    is_set: true,
    hint: 'WXYZ',
    verify_status: 'verified',
    verified_at: '2026-11-12T10:00:00Z',
  }),
  entry('anthropic'),
  entry('web_search'),
  entry('pushover'),
];

function routeGet(mode = 'paper') {
  return (url: string) => {
    if (url.endsWith('/system/environment'))
      return Promise.resolve({ data: { configured_mode: mode } });
    return Promise.resolve({ data: ENTRIES });
  };
}

function renderCard(ui: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe('KeySetCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedGet.mockImplementation(routeGet());
  });

  it('shows each provider masked: set with its last four characters, or not set', async () => {
    renderCard(<KeySetCard scope="mine" title="API keys" description="" canEdit />);

    const openai = await screen.findByTestId('key-openai');
    expect(openai).toHaveTextContent('ends in WXYZ');
    expect(openai).toHaveTextContent('Verified 12.11.2026');
    expect(screen.getByTestId('key-alpaca')).toHaveTextContent('Not set');
    expect(within(openai).getByRole('button', { name: 'Replace' })).toBeInTheDocument();
  });

  it('saves a new key with its provider fields', async () => {
    mockedPut.mockResolvedValue({ data: entry('alpaca', { is_set: true, hint: '1234' }) });
    const user = userEvent.setup();
    renderCard(<KeySetCard scope="mine" title="API keys" description="" canEdit />);

    const alpaca = await screen.findByTestId('key-alpaca');
    await user.click(within(alpaca).getByRole('button', { name: 'Add' }));
    await user.type(within(alpaca).getByLabelText('Key ID'), 'PK1234');
    await user.type(within(alpaca).getByLabelText('Secret key'), 's3cret');
    await user.click(within(alpaca).getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(mockedPut).toHaveBeenCalledWith('/api/v1/me/credentials/alpaca', {
        key_id: 'PK1234',
        secret: 's3cret',
      }),
    );
  });

  it("shows the provider's reason when a key is rejected", async () => {
    mockedPut.mockRejectedValue(
      Object.assign(new axios.AxiosError('422'), {
        response: { status: 422, data: { detail: 'OpenAI rejected the key' } },
      }),
    );
    const user = userEvent.setup();
    renderCard(<KeySetCard scope="mine" title="API keys" description="" canEdit />);

    const openai = await screen.findByTestId('key-openai');
    await user.click(within(openai).getByRole('button', { name: 'Replace' }));
    await user.type(within(openai).getByLabelText('API key'), 'bad');
    await user.click(within(openai).getByRole('button', { name: 'Save' }));

    expect(await within(openai).findByRole('alert')).toHaveTextContent(
      'OpenAI rejected the key',
    );
  });

  it('offers no changes without edit rights', async () => {
    renderCard(<KeySetCard scope="mine" title="API keys" description="" canEdit={false} />);
    await screen.findByTestId('key-openai');
    expect(screen.queryByRole('button', { name: /Add|Replace|Remove/ })).not.toBeInTheDocument();
  });

  it('needs no Alpaca keys on a mocked brokerage', async () => {
    mockedGet.mockImplementation(routeGet('mock'));
    renderCard(<KeySetCard scope="mine" title="API keys" description="" canEdit />);
    const alpaca = await screen.findByTestId('key-alpaca');
    await waitFor(() => expect(alpaca).toHaveTextContent('no keys needed'));
    expect(within(alpaca).queryByRole('button')).not.toBeInTheDocument();
  });

  it('lists only the requested providers, against the platform key set', async () => {
    renderCard(
      <KeySetCard
        scope="platform"
        title="Platform keys"
        description=""
        canEdit
        providers={['openai', 'alpaca']}
      />,
    );
    await screen.findByTestId('key-openai');
    expect(screen.queryByTestId('key-pushover')).not.toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/admin/platform-credentials');
  });
});
