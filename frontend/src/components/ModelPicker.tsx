import { useId, useState } from 'react';
import type { ModelCatalogEntry } from '../types/api';

export const modelLabel = (m: ModelCatalogEntry) =>
  m.retired ? `${m.name} (retired)` : m.name;

/** Display name for a model id, "(retired)"-suffixed when the catalog flags it. */
export function modelDisplayName(current: string, catalog: ModelCatalogEntry[]): string {
  const entry = catalog.find((m) => m.id === current);
  return entry ? modelLabel(entry) : current;
}

interface ChangeModelMutation {
  isPending: boolean;
  isError: boolean;
  mutate: (model: string, options: { onSuccess: () => void }) => void;
  reset?: () => void;
}

/**
 * A model picker over the catalog (retired models listed but not selectable, unless
 * current) with a confirm button once a different model is chosen, plus progress, success
 * and error feedback. Renders a `dt`/`dd` pair, so it belongs inside a description list.
 * Presentational: the caller supplies the change mutation.
 */
export function ModelPicker({
  label = 'Model',
  current,
  catalog,
  mutation,
  note,
}: {
  label?: string;
  current: string;
  catalog: ModelCatalogEntry[];
  mutation: ChangeModelMutation;
  /** Extra guidance shown while the current model is retired. */
  note?: string;
}) {
  const id = useId();
  const [choice, setChoice] = useState<string | null>(null);
  const [savedName, setSavedName] = useState<string | null>(null);
  const selected = choice ?? current;
  const currentEntry = catalog.find((m) => m.id === current);
  const options = currentEntry
    ? catalog
    : [{ id: current, name: current, retired: false }, ...catalog];
  const status = mutation.isPending
    ? 'Updating…'
    : savedName && selected === current
      ? `Model changed to ${savedName}.`
      : '';

  return (
    <>
      <dt>
        <label
          htmlFor={id}
          className="text-xs font-semibold uppercase tracking-wide text-slate-500"
        >
          {label}
        </label>
      </dt>
      <dd>
        <select
          id={id}
          className="block w-full min-w-0 rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900 disabled:cursor-not-allowed disabled:opacity-60"
          value={selected}
          disabled={mutation.isPending}
          aria-describedby={currentEntry?.retired ? `${id}-retired` : undefined}
          onChange={(e) => {
            setChoice(e.target.value);
            setSavedName(null);
            mutation.reset?.();
          }}
        >
          {options.map((m) => (
            <option key={m.id} value={m.id} disabled={m.retired && m.id !== current}>
              {modelLabel(m)}
            </option>
          ))}
        </select>
        {currentEntry?.retired && (
          <p id={`${id}-retired`} className="mt-1 text-xs text-red-700">
            This model is retired — choose another.{note ? ` ${note}` : ''}
          </p>
        )}
        {selected !== current && (
          <button
            type="button"
            className="mt-2 rounded bg-emerald-600 px-3 py-1 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
            disabled={mutation.isPending}
            onClick={() =>
              mutation.mutate(selected, {
                onSuccess: () => {
                  setSavedName(catalog.find((m) => m.id === selected)?.name ?? selected);
                  setChoice(null);
                },
              })
            }
          >
            Change model
          </button>
        )}
        <p role="status" aria-live="polite" className="mt-1 min-h-4 text-xs text-slate-500">
          {status}
        </p>
        {mutation.isError && (
          <p role="alert" className="mt-1 text-xs text-red-700">
            Could not change the model.
          </p>
        )}
      </dd>
    </>
  );
}
