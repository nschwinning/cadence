import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import axios from 'axios';
import { KeysNeededBanner, MissingKeysBanner } from './MissingKeysBanner';
import { MISSING_KEYS_EVENT, reportMissingKeys } from './session';
import { apiClient } from '../api/client';
import type { CredentialProvider } from '../types/api';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>();
  actual.apiClient.get = vi.fn();
  return actual;
});

const mockedGet = vi.mocked(apiClient.get);

function credentials(set: CredentialProvider[], mode = 'paper') {
  const all: CredentialProvider[] = ['alpaca', 'openai', 'anthropic', 'web_search', 'pushover'];
  return (url: string) =>
    Promise.resolve({
      data: url.endsWith('/system/environment')
        ? { configured_mode: mode }
        : all.map((provider) => ({ provider, is_set: set.includes(provider) })),
    });
}

function renderWith(ui: ReactNode, path = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Wait until both queries (keys, environment) have answered and React re-rendered. */
async function settled() {
  await waitFor(() => expect(mockedGet).toHaveBeenCalledTimes(2));
  await act(async () => {
    await Promise.resolve();
  });
}

describe('MissingKeysBanner', () => {
  it('prompts to add the missing keys in Settings', () => {
    renderWith(<MissingKeysBanner />);
    act(() => reportMissingKeys({ detail: 'Missing your keys: OpenAI.', platform: false }));
    expect(screen.getByRole('alert')).toHaveTextContent('Missing your keys: OpenAI.');
    expect(screen.getByRole('link', { name: 'Open Settings' })).toHaveAttribute(
      'href',
      '/settings#keys',
    );
  });

  it('points to the Admin page for missing platform keys', () => {
    renderWith(<MissingKeysBanner />);
    act(() => reportMissingKeys({ detail: 'Missing platform keys: OpenAI.', platform: true }));
    expect(screen.getByRole('link', { name: 'Open the Admin page' })).toHaveAttribute(
      'href',
      '/admin',
    );
  });

  it('is raised by the API client on a 409 missing_keys', async () => {
    const seen: unknown[] = [];
    const listener = (event: Event) => seen.push((event as CustomEvent).detail);
    window.addEventListener(MISSING_KEYS_EVENT, listener);
    const error = Object.assign(new axios.AxiosError('409'), {
      response: {
        status: 409,
        data: { code: 'missing_keys', missing: ['alpaca'], platform: false, detail: 'Add keys' },
      },
    });
    // Run the client's response interceptor on the failure.
    const handlers = (
      apiClient.interceptors.response as unknown as {
        handlers: { rejected: (e: unknown) => Promise<unknown> }[];
      }
    ).handlers;
    await expect(handlers[0].rejected(error)).rejects.toBe(error);
    window.removeEventListener(MISSING_KEYS_EVENT, listener);
    expect(seen).toEqual([{ detail: 'Add keys', platform: false }]);
  });
});

describe('KeysNeededBanner', () => {
  beforeEach(() => vi.clearAllMocks());

  it('asks for Alpaca and an AI key when neither is set', async () => {
    mockedGet.mockImplementation(credentials(['pushover']));
    renderWith(<KeysNeededBanner />);
    const banner = await screen.findByTestId('keys-needed');
    expect(banner).toHaveTextContent('Alpaca (to trade)');
    expect(banner).toHaveTextContent('OpenAI or Anthropic (for the AI)');
  });

  it('stays hidden once trading and AI keys are set', async () => {
    mockedGet.mockImplementation(credentials(['alpaca', 'anthropic']));
    renderWith(<KeysNeededBanner />);
    await settled();
    expect(screen.queryByTestId('keys-needed')).not.toBeInTheDocument();
  });

  it('needs no Alpaca keys on a mocked brokerage', async () => {
    mockedGet.mockImplementation(credentials(['openai'], 'mock'));
    renderWith(<KeysNeededBanner />);
    await settled();
    expect(screen.queryByTestId('keys-needed')).not.toBeInTheDocument();
  });
});
