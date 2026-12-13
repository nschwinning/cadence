import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError } from 'axios';
import { QueryErrorState } from './QueryErrorState';

describe('QueryErrorState', () => {
  it('explains a timeout and retries on demand', async () => {
    const onRetry = vi.fn();
    render(
      <QueryErrorState
        title="Overview unavailable"
        error={new AxiosError('timeout', 'ECONNABORTED')}
        onRetry={onRetry}
      />,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('Overview unavailable');
    expect(screen.getByRole('alert')).toHaveTextContent(/timed out/i);
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('disables Retry while a retry is in flight', () => {
    render(
      <QueryErrorState title="X" error={new Error('x')} onRetry={vi.fn()} retrying />,
    );
    expect(screen.getByRole('button', { name: 'Retrying…' })).toBeDisabled();
  });
});
