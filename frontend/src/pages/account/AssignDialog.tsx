import { useState } from 'react';
import { useAssignDiscrepancy } from '../../api/account';
import { describeRequestError } from '../../api/errors';
import { BUTTON_CLASS } from '../../components/Card';
import { formatQuantity } from '../../lib/format';
import type { AccountPosition, AssignmentCreate } from '../../types/api';
import { useOwnOwners } from './useOwnOwners';

const EXTERNAL = 'external';
const NOTE_MAX = 500;

function initialOwner(position: AccountPosition): string {
  const current = position.assignment;
  if (current) return current.owner_id ? `${current.owner_kind}:${current.owner_id}` : EXTERNAL;
  const source = position.likely_source;
  if (source?.kind === 'owner' && source.owner_kind && source.owner_id) {
    return `${source.owner_kind}:${source.owner_id}`;
  }
  return '';
}

function toPayload(owner: string, note: string): AssignmentCreate {
  const trimmed = note.trim() || null;
  if (owner === EXTERNAL) return { owner_kind: 'external', owner_id: null, note: trimmed };
  const [kind, id] = owner.split(':');
  return { owner_kind: kind as 'ai_session' | 'bot', owner_id: id, note: trimmed };
}

/** Record which portfolio or bot (or nothing in Cadence) a discrepancy belongs to. */
export function AssignDialog({
  position,
  onClose,
}: {
  position: AccountPosition;
  onClose: () => void;
}) {
  const { portfolios, bots } = useOwnOwners();
  const assign = useAssignDiscrepancy();
  const [owner, setOwner] = useState(() => initialOwner(position));
  const [note, setNote] = useState('');
  const quantity = Math.abs(position.broker_quantity - position.cadence_quantity);

  return (
    <form
      className="mx-auto w-full max-w-lg rounded-lg bg-white p-6 shadow-xl"
      onSubmit={(e) => {
        e.preventDefault();
        assign.mutate(
          { symbol: position.symbol, payload: toPayload(owner, note) },
          { onSuccess: onClose },
        );
      }}
    >
      <h2 className="text-lg font-semibold text-slate-900">Assign {position.symbol}</h2>
      <p className="mt-2 text-sm text-slate-600">
        Record where the {position.status} of {formatQuantity(quantity)} comes from. This is a
        note for your records only: no order is sent and no portfolio or bot changes.
      </p>
      <label htmlFor="assign-owner" className="mt-4 block text-sm font-medium text-slate-700">
        Owner
      </label>
      <select
        id="assign-owner"
        value={owner}
        onChange={(e) => setOwner(e.target.value)}
        className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900"
      >
        <option value="" disabled>
          Choose an owner…
        </option>
        {portfolios.length > 0 && (
          <optgroup label="Portfolios">
            {portfolios.map((o) => (
              <option key={o.id} value={`ai_session:${o.id}`}>
                {o.label}
              </option>
            ))}
          </optgroup>
        )}
        {bots.length > 0 && (
          <optgroup label="Bots">
            {bots.map((o) => (
              <option key={o.id} value={`bot:${o.id}`}>
                {o.label}
              </option>
            ))}
          </optgroup>
        )}
        <option value={EXTERNAL}>Outside Cadence</option>
      </select>
      <label htmlFor="assign-note" className="mt-4 block text-sm font-medium text-slate-700">
        Note (optional)
      </label>
      <textarea
        id="assign-note"
        value={note}
        maxLength={NOTE_MAX}
        rows={3}
        onChange={(e) => setNote(e.target.value)}
        className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-sm text-slate-900"
      />
      {assign.isError && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          Could not assign: {describeRequestError(assign.error).message}
        </p>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_CLASS} onClick={onClose}>
          Cancel
        </button>
        <button
          type="submit"
          disabled={owner === '' || assign.isPending}
          className="rounded bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {assign.isPending ? 'Assigning…' : 'Confirm'}
        </button>
      </div>
    </form>
  );
}
