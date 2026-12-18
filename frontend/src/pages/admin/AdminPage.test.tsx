import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AdminPage } from './AdminPage';
import { apiClient } from '../../api/client';
import type { AdminSettings } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}));

const roles = vi.hoisted(() => ({ current: new Set(['viewer', 'trader', 'admin']) }));
vi.mock('../../auth/useRoles', () => ({
  useRoles: () => roles.current,
  useHasRole: (role: string) => roles.current.has(role),
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPut = vi.mocked(apiClient.put);

function settings(overrides: Partial<AdminSettings> = {}): AdminSettings {
  return {
    recommender_model: 'gpt-6-luna',
    recommender_model_source: 'env',
    recommender_model_retired: false,
    models: [
      { id: 'gpt-5-mini', name: 'GPT-5 Mini', retired: true },
      { id: 'gpt-6-luna', name: 'GPT-6 Luna', retired: false },
      { id: 'gpt-6-sol', name: 'GPT-6 Sol', retired: false },
    ],
    ...overrides,
  };
}

/** Answer the settings with `settingsData` and every other read (the key sets) empty. */
function serve(settingsData: AdminSettings | Error = settings()) {
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/admin/settings')) {
      return settingsData instanceof Error
        ? Promise.reject(settingsData)
        : Promise.resolve({ data: settingsData });
    }
    return Promise.resolve({ data: [] });
  });
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <AdminPage />
    </QueryClientProvider>,
  );
}

describe('AdminPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    roles.current = new Set(['viewer', 'trader', 'admin']);
  });

  it('shows the platform settings without any account figures', async () => {
    serve();

    renderPage();

    expect(await screen.findByTestId('recommender-current')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Platform keys' })).toBeInTheDocument();
    expect(screen.queryByText('Cash check')).not.toBeInTheDocument();
    expect(mockedGet).not.toHaveBeenCalledWith('/api/v1/account');
  });

  describe('recommender model card', () => {
    it('shows the current model and its source, offering only non-retired models', async () => {
      serve();
      renderPage();

      const current = await screen.findByTestId('recommender-current');
      expect(current).toHaveTextContent('GPT-6 Luna');
      expect(current).toHaveTextContent('deployment default');
      const select = screen.getByLabelText('Model');
      expect(within(select).queryByRole('option', { name: /GPT-5 Mini/ })).toBeNull();
      expect(within(select).getByRole('option', { name: 'GPT-6 Sol' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
      expect(screen.getByText(/mapped in the LiteLLM gateway/)).toBeInTheDocument();
    });

    it('saves the chosen model', async () => {
      serve();
      mockedPut.mockResolvedValue({
        data: settings({ recommender_model: 'gpt-6-sol', recommender_model_source: 'setting' }),
      });
      renderPage();

      await screen.findByTestId('recommender-current');
      await userEvent.selectOptions(screen.getByLabelText('Model'), 'gpt-6-sol');
      await userEvent.click(screen.getByRole('button', { name: 'Save' }));

      expect(mockedPut).toHaveBeenCalledWith('/api/v1/admin/settings/recommender-model', {
        model: 'gpt-6-sol',
      });
      expect(await screen.findByText('Model changed to GPT-6 Sol.')).toBeInTheDocument();
    });

    it('reports a failed save', async () => {
      serve();
      mockedPut.mockRejectedValue(new Error('422'));
      renderPage();

      await screen.findByTestId('recommender-current');
      await userEvent.selectOptions(screen.getByLabelText('Model'), 'gpt-6-sol');
      await userEvent.click(screen.getByRole('button', { name: 'Save' }));

      expect(await screen.findByText(/Could not save the model/)).toBeInTheDocument();
    });

    it('is hidden from non-admins, who never request the setting', async () => {
      roles.current = new Set(['viewer', 'trader']);
      serve();
      renderPage();

      expect(await screen.findByRole('heading', { name: 'Platform keys' })).toBeInTheDocument();
      expect(screen.queryByRole('heading', { name: 'Recommender model' })).not.toBeInTheDocument();
      expect(mockedGet).not.toHaveBeenCalledWith('/api/v1/admin/settings');
    });

    it('warns prominently when the effective model is retired', async () => {
      serve(settings({ recommender_model: 'gpt-5-mini', recommender_model_retired: true }));
      renderPage();

      expect(await screen.findByText(/This model is retired by the provider/)).toBeInTheDocument();
      expect(screen.getByTestId('recommender-current')).toHaveTextContent('GPT-5 Mini (retired)');
      // A retired value is never selectable, so Save stays disabled until another is chosen.
      expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    });
  });
});
