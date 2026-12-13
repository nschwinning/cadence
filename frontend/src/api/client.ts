import axios from 'axios';
import {
  currentAccessToken,
  reportForbidden,
  reportMissingKeys,
  reportUnauthorized,
} from '../auth/session';
import type { HealthResponse, MissingKeysError } from '../types/api';

/** How long any API request may take before it fails with a timeout. */
export const REQUEST_TIMEOUT_MS = 20_000;

/**
 * Single shared axios instance for all backend calls.
 *
 * `baseURL` defaults to an empty string so requests are same-origin and
 * relative, which lets the Vite dev proxy (see vite.config.ts) forward
 * `/api` and `/health` to the backend without CORS. Set `VITE_API_URL` to
 * target an absolute backend origin instead.
 */
export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '',
  // Never leave a view spinning on a hung backend: fail so the UI can show an error.
  timeout: REQUEST_TIMEOUT_MS,
});

// Send the signed-in user's access token on every request (none while login is off).
apiClient.interceptors.request.use((config) => {
  const token = currentAccessToken();
  if (token) config.headers.set('Authorization', `Bearer ${token}`);
  return config;
});

// 401: the session is gone or expired — log in again. 403: show a permission notice.
// 409 `missing_keys`: prompt to add the missing keys in Settings (or the Admin page).
apiClient.interceptors.response.use(undefined, (error: unknown) => {
  if (axios.isAxiosError(error)) {
    if (error.response?.status === 401) reportUnauthorized();
    if (error.response?.status === 403) {
      const detail = (error.response.data as { detail?: unknown } | undefined)?.detail;
      reportForbidden(typeof detail === 'string' ? detail : undefined);
    }
    const body = error.response?.data as Partial<MissingKeysError> | undefined;
    if (error.response?.status === 409 && body?.code === 'missing_keys') {
      reportMissingKeys({
        detail: typeof body.detail === 'string' ? body.detail : 'Add your keys in Settings.',
        platform: body.platform === true,
      });
    }
  }
  return Promise.reject(error);
});

/** Fetch the backend health status. Always resolves to a typed payload on 200. */
export async function getHealth(): Promise<HealthResponse> {
  const { data } = await apiClient.get<HealthResponse>('/health');
  return data;
}
