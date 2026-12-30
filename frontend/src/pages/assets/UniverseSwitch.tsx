import { Link } from 'react-router-dom';
import { useUniverses } from '../../api/universe';
import { QueryErrorState } from '../../components/QueryErrorState';
import { assetsPath } from '../../lib/universes';
import type { AssetUniverse, Universe } from '../../types/api';

function summary(universe: Universe): string {
  return universe.kind === 'index'
    ? `Index: ${universe.index} · ${universe.current_stocks} stocks`
    : `No index · ${universe.current_assets} asset${universe.current_assets === 1 ? '' : 's'}`;
}

/** Links to each universe on the Assets page, with its index and number of assets. */
export function UniverseSwitch({ shown }: { readonly shown: AssetUniverse }) {
  const { data: universes, isError, error, refetch, isFetching } = useUniverses();
  if (isError) {
    return (
      <QueryErrorState
        title="Universes unavailable"
        error={error}
        onRetry={() => void refetch()}
        retrying={isFetching}
      />
    );
  }
  return (
    <nav aria-label="Universe" className="flex flex-wrap gap-3">
      {universes?.map((universe) => (
        <Link
          key={universe.key}
          to={assetsPath(universe.key)}
          aria-current={universe.key === shown ? 'page' : undefined}
          className={`min-w-0 flex-1 rounded-lg border px-4 py-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 sm:max-w-xs ${
            universe.key === shown
              ? 'border-emerald-500 bg-emerald-50'
              : 'border-slate-200 bg-white hover:bg-slate-50'
          }`}
        >
          <span className="block font-semibold text-slate-900">{universe.name}</span>
          <span className="block text-sm text-slate-600">{summary(universe)}</span>
        </Link>
      ))}
    </nav>
  );
}
