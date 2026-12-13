import { describeRequestError } from '../api/errors';

interface QueryErrorStateProps {
  error: unknown;
  onRetry: () => void;
  /** Short heading naming what failed to load, e.g. "Overview unavailable". */
  title: string;
  /** True while a retry is in flight. */
  retrying?: boolean;
  className?: string;
}

/** Shared error state for a failed query: what happened, in plain words, plus Retry. */
export function QueryErrorState({
  error,
  onRetry,
  title,
  retrying = false,
  className = 'max-w-md',
}: QueryErrorStateProps) {
  const { message } = describeRequestError(error);
  return (
    <div
      role="alert"
      className={`${className} rounded-lg border border-red-300 bg-red-50 p-4 text-red-800`}
    >
      <p className="font-semibold">{title}</p>
      <p className="mt-1 text-sm">{message}</p>
      <button
        type="button"
        onClick={onRetry}
        disabled={retrying}
        className="mt-3 rounded border border-red-300 bg-white px-3 py-1 text-sm font-medium text-red-800 hover:bg-red-100 disabled:opacity-60"
      >
        {retrying ? 'Retrying…' : 'Retry'}
      </button>
    </div>
  );
}

export default QueryErrorState;
