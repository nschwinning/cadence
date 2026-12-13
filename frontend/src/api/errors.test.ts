import { describe, it, expect } from 'vitest';
import { AxiosError } from 'axios';
import { describeRequestError, shouldRetryRequest } from './errors';

function responseError(status: number, data: unknown = {}) {
  return new AxiosError('failed', 'ERR_BAD_RESPONSE', undefined, undefined, {
    status,
    statusText: '',
    data,
    headers: {},
    config: { headers: {} } as never,
  });
}

describe('describeRequestError', () => {
  it('classifies a timeout', () => {
    const error = new AxiosError('timeout of 20000ms exceeded', 'ECONNABORTED');
    expect(describeRequestError(error).kind).toBe('timeout');
    expect(describeRequestError(error).message).toMatch(/timed out/i);
  });

  it('classifies a network failure with no response', () => {
    const error = new AxiosError('Network Error', 'ERR_NETWORK');
    expect(describeRequestError(error).kind).toBe('network');
  });

  it('classifies server, unauthorised, forbidden and client errors', () => {
    expect(describeRequestError(responseError(503)).kind).toBe('server');
    expect(describeRequestError(responseError(401)).kind).toBe('unauthorized');
    expect(describeRequestError(responseError(403)).kind).toBe('forbidden');
    const client = describeRequestError(responseError(422, { detail: 'Bad model' }));
    expect(client.kind).toBe('client');
    expect(client.message).toBe('Bad model');
  });

  it('treats a non-HTTP error as unknown', () => {
    expect(describeRequestError(new Error('boom')).kind).toBe('unknown');
  });
});

describe('shouldRetryRequest', () => {
  it('retries a transient failure once', () => {
    expect(shouldRetryRequest(0, new AxiosError('x', 'ECONNABORTED'))).toBe(true);
    expect(shouldRetryRequest(0, responseError(500))).toBe(true);
    expect(shouldRetryRequest(1, responseError(500))).toBe(false);
  });

  it('never retries a client error', () => {
    expect(shouldRetryRequest(0, responseError(401))).toBe(false);
    expect(shouldRetryRequest(0, responseError(404))).toBe(false);
  });
});
