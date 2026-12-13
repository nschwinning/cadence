import axios from 'axios';

export type RequestErrorKind =
  | 'timeout'
  | 'network'
  | 'unauthorized'
  | 'forbidden'
  | 'client'
  | 'server'
  | 'unknown';

export interface RequestErrorInfo {
  kind: RequestErrorKind;
  /** One-line plain-language explanation of what went wrong. */
  message: string;
}

/** Classify a failed API request into something a person can act on. */
export function describeRequestError(error: unknown): RequestErrorInfo {
  if (!axios.isAxiosError(error)) {
    return { kind: 'unknown', message: 'Something went wrong while loading this.' };
  }
  const status = error.response?.status;
  if (status === undefined) {
    if (error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT') {
      return {
        kind: 'timeout',
        message: 'The request timed out — the service is slow or unreachable.',
      };
    }
    return {
      kind: 'network',
      message: 'The service could not be reached. Check the connection and try again.',
    };
  }
  if (status === 401) {
    return { kind: 'unauthorized', message: 'Your session has expired. Sign in again.' };
  }
  if (status === 403) {
    return { kind: 'forbidden', message: 'You do not have permission to view this.' };
  }
  if (status >= 500) {
    return { kind: 'server', message: 'The service reported an error. Try again in a moment.' };
  }
  const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail;
  return {
    kind: 'client',
    message: typeof detail === 'string' ? detail : 'The request was rejected.',
  };
}

/** Retry a failed query at most once, and never when the server rejected it (4xx). */
export function shouldRetryRequest(failureCount: number, error: unknown): boolean {
  if (failureCount >= 1) return false;
  if (axios.isAxiosError(error)) {
    const status = error.response?.status;
    if (status !== undefined && status >= 400 && status < 500) return false;
  }
  return true;
}
