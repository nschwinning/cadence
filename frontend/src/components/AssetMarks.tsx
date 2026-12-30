import { UNIVERSE_NAMES } from '../lib/universes';
import type { AssetUniverse } from '../types/api';

/** Marks a stock an automatic update removed from a list and a portfolio still holds. */
export function BeingRemovedBadge() {
  return (
    <span
      title="Portfolios sell it first, then it leaves this list."
      className="inline-flex items-center rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-medium text-red-800"
    >
      Being removed
    </span>
  );
}

/** Marks a universe stock the monthly update has to keep. */
export function PinnedBadge() {
  return (
    <span
      title="The monthly update does not remove it."
      className="inline-flex items-center rounded-full bg-sky-100 px-2.5 py-0.5 text-xs font-medium text-sky-800"
    >
      Pinned
    </span>
  );
}

/** Names a universe a stock is in. */
export function UniverseBadge({ universe }: { readonly universe: AssetUniverse }) {
  return (
    <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
      {UNIVERSE_NAMES[universe]}
    </span>
  );
}
