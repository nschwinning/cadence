import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { modelProvider, useUsableModels } from './credentials';
import { apiClient } from './client';

vi.mock('./client', () => ({ apiClient: { get: vi.fn() } }));

const mockedGet = vi.mocked(apiClient.get);

function ModelList() {
  const models = useUsableModels();
  return <p data-testid="models">{models === null ? 'loading' : models.map((m) => m.id).join(',')}</p>;
}

describe('useUsableModels', () => {
  it('offers only models whose provider the user has a key for', async () => {
    mockedGet.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.endsWith('/models')
          ? [
              { id: 'gpt-5-mini', name: 'GPT-5 mini' },
              { id: 'claude-sonnet-5-5', name: 'Claude Sonnet 5.5' },
            ]
          : [
              { provider: 'openai', is_set: false },
              { provider: 'anthropic', is_set: true },
            ],
      }),
    );
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ModelList />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('claude-sonnet-5-5')).toBeInTheDocument();
  });

  it('maps model ids to their provider', () => {
    expect(modelProvider('claude-haiku-4-5')).toBe('anthropic');
    expect(modelProvider('gpt-6-luna')).toBe('openai');
  });
});
