/** Marks a stock an automatic update removed and a portfolio still holds. */
export function BeingRemovedBadge() {
  return (
    <span
      title="Portfolios sell it first; it is deleted once nobody holds it."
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
