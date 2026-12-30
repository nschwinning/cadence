import { useId, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { listAssets } from '../api/assets';
import { useUniverses } from '../api/universe';
import {
  findStockUniverse,
  parseUniverseKey,
  UNIVERSE_KEYS,
  UNIVERSE_NAMES,
} from '../lib/universes';
import type { Asset, UniverseKey } from '../types/api';

/** The universes the stock is in, without those it is being removed from. */
function universesOf(asset: Asset): readonly UniverseKey[] {
  return UNIVERSE_KEYS.filter((key) =>
    asset.lists.some((entry) => entry.list === key && entry.removal_requested_at === null),
  );
}

/**
 * A searchable multi-select over the stocks of all universes. There is no free-text
 * entry, so only stocks the server accepts can be selected. Instead of single stocks the
 * user can choose all eligible stocks of one universe, which the server resolves.
 */
export function AssetPicker({
  selected,
  onChange,
  wholeUniverse,
  onWholeUniverseChange,
  wholeUniverseLabel = 'Trade all eligible stocks of one universe',
  wholeUniverseNote = 'The bot will trade every stock of this universe that is eligible when it is created.',
}: {
  /** Currently selected tickers (uppercase). */
  selected: string[];
  onChange: (tickers: string[]) => void;
  /** The universe whose eligible stocks are all chosen, or null for the single picks. */
  wholeUniverse: UniverseKey | null;
  onWholeUniverseChange: (universe: UniverseKey | null) => void;
  wholeUniverseLabel?: string;
  wholeUniverseNote?: string;
}) {
  const [search, setSearch] = useState('');
  const listboxId = useId();
  const universeSelectId = useId();
  const { data: universes } = useUniverses();
  const trimmed = search.trim();

  // Typeahead over the eligible universe stocks. Disabled while "whole universe"
  // is on (the set is resolved on the backend) and until a search term exists.
  const { data, isFetching } = useQuery({
    queryKey: ['asset-picker', trimmed],
    queryFn: () =>
      listAssets({
        limit: 20,
        offset: 0,
        search: trimmed,
        sort: 'ticker',
        direction: 'asc',
        categories: ['stock'],
        sectors: [],
        lists: UNIVERSE_KEYS,
      }),
    enabled: wholeUniverse === null && trimmed.length > 0,
  });

  const selectedSet = useMemo(() => new Set(selected), [selected]);
  // Hide already-selected tickers and stocks that are leaving every universe.
  const results: Asset[] = (data?.items ?? []).filter(
    (a) => !selectedSet.has(a.ticker) && universesOf(a).length > 0,
  );

  const add = (ticker: string) => {
    if (selectedSet.has(ticker)) return;
    onChange([...selected, ticker]);
    setSearch('');
  };

  const remove = (ticker: string) => {
    onChange(selected.filter((t) => t !== ticker));
  };

  return (
    <div className="flex flex-col gap-2">
      <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
        <input
          type="checkbox"
          checked={wholeUniverse !== null}
          onChange={(e) => onWholeUniverseChange(e.target.checked ? 'sp500' : null)}
          className="h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
        />
        {wholeUniverseLabel}
      </label>

      {wholeUniverse !== null ? (
        <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2">
          <label htmlFor={universeSelectId} className="block text-sm font-medium text-slate-700">
            Universe
          </label>
          <select
            id={universeSelectId}
            value={wholeUniverse}
            onChange={(e) => onWholeUniverseChange(parseUniverseKey(e.target.value))}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
          >
            {UNIVERSE_KEYS.map((key) => {
              const eligible = findStockUniverse(universes, key)?.eligible_stocks;
              return (
                <option key={key} value={key} disabled={eligible === 0}>
                  {UNIVERSE_NAMES[key]}
                  {eligible === 0 && ' (no stocks yet)'}
                  {eligible !== undefined && eligible > 0 && ` (${eligible} eligible stocks)`}
                </option>
              );
            })}
          </select>
          <p className="mt-2 text-xs text-slate-600">{wholeUniverseNote}</p>
        </div>
      ) : (
        <>
          <div>
            <input
              type="text"
              role="combobox"
              aria-expanded={results.length > 0}
              aria-controls={listboxId}
              aria-autocomplete="list"
              aria-label="Search universe equities"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search tickers, e.g. AAPL"
              className="mt-1 w-full rounded border border-slate-300 px-3 py-1.5 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
            />
            {trimmed.length > 0 && (
              <ul
                id={listboxId}
                role="listbox"
                aria-label="Matching universe equities"
                className="mt-1 max-h-48 overflow-y-auto rounded border border-slate-200 bg-white text-sm shadow-sm"
              >
                {isFetching && results.length === 0 && (
                  <li className="px-3 py-2 text-slate-400">Searching…</li>
                )}
                {!isFetching && results.length === 0 && (
                  <li className="px-3 py-2 text-slate-400">
                    No eligible universe equities match.
                  </li>
                )}
                {results.map((a) => (
                  <li key={a.id} role="option" aria-selected={false}>
                    <button
                      type="button"
                      onClick={() => add(a.ticker)}
                      className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-slate-50 focus:bg-slate-50 focus:outline-none"
                    >
                      <span className="font-semibold text-slate-900">
                        {a.ticker}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-xs text-slate-500">
                        {a.name ?? ''}
                      </span>
                      <span className="shrink-0 text-xs text-slate-500">
                        {universesOf(a)
                          .map((key) => UNIVERSE_NAMES[key])
                          .join(', ')}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="flex flex-wrap gap-2" aria-label="Selected tickers">
            {selected.length === 0 ? (
              <p className="text-xs text-slate-500">
                No tickers selected yet. Search and pick at least one eligible
                universe equity.
              </p>
            ) : (
              selected.map((ticker) => (
                <span
                  key={ticker}
                  className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800"
                >
                  {ticker}
                  <button
                    type="button"
                    onClick={() => remove(ticker)}
                    aria-label={`Remove ${ticker}`}
                    className="text-emerald-700 hover:text-emerald-900"
                  >
                    ×
                  </button>
                </span>
              ))
            )}
          </div>
        </>
      )}
    </div>
  );
}

export default AssetPicker;
