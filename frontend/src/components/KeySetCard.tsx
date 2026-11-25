import { useState } from 'react';
import axios from 'axios';
import {
  type KeySetScope,
  useCredentials,
  useRemoveCredential,
  useSaveCredential,
} from '../api/credentials';
import { useEnvironment } from '../api/system';
import type { CredentialEntry, CredentialProvider, CredentialSaveRequest } from '../types/api';

interface Field {
  name: keyof CredentialSaveRequest;
  label: string;
  secret: boolean;
}

interface ProviderInfo {
  label: string;
  purpose: string;
  fields: Field[];
}

/** What each provider's keys are for, and the fields its entry needs. */
const PROVIDERS: Record<CredentialProvider, ProviderInfo> = {
  alpaca: {
    label: 'Alpaca',
    purpose: 'Trades your portfolios and bots, and supplies market data and news.',
    fields: [
      { name: 'key_id', label: 'Key ID', secret: false },
      { name: 'secret', label: 'Secret key', secret: true },
    ],
  },
  openai: {
    label: 'OpenAI',
    purpose: 'Runs AI portfolios and orchestrators on GPT models.',
    fields: [{ name: 'api_key', label: 'API key', secret: true }],
  },
  anthropic: {
    label: 'Anthropic',
    purpose: 'Runs AI portfolios and orchestrators on Claude models.',
    fields: [{ name: 'api_key', label: 'API key', secret: true }],
  },
  web_search: {
    label: 'Web search',
    purpose: "The AI's web research (Serper or SerpAPI).",
    fields: [{ name: 'api_key', label: 'API key', secret: true }],
  },
  pushover: {
    label: 'Pushover',
    purpose: 'Push notifications (optional).',
    fields: [
      { name: 'user', label: 'User key', secret: true },
      { name: 'token', label: 'App token', secret: true },
    ],
  },
};

const SEARCH_PROVIDERS = [
  { id: 'serper', name: 'Serper' },
  { id: 'serpapi', name: 'SerpAPI' },
];

const FIELD_CLASS =
  'mt-1 block w-full rounded border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none';
const BUTTON_CLASS =
  'rounded border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60';

/** A save/remove failure as a user-facing message (the API's reason when it gives one). */
function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string' && detail) return detail;
  }
  return 'Could not save the keys. Please try again.';
}

/** "Verified 12.11.2026", "Imported, not verified" or "Saved, not checked". */
function verifyLabel(entry: CredentialEntry): string {
  if (entry.verify_status === 'verified' && entry.verified_at) {
    const [y, m, d] = entry.verified_at.slice(0, 10).split('-');
    return `Verified ${d}.${m}.${y}`;
  }
  return entry.provider === 'web_search' ? 'Saved, not checked' : 'Not verified';
}

function KeyForm({
  provider,
  saving,
  error,
  onSave,
  onCancel,
}: {
  provider: CredentialProvider;
  saving: boolean;
  error: string | null;
  onSave: (body: CredentialSaveRequest) => void;
  onCancel: () => void;
}) {
  const info = PROVIDERS[provider];
  const [values, setValues] = useState<CredentialSaveRequest>(
    provider === 'web_search' ? { search_provider: 'serper' } : {},
  );
  const complete = info.fields.every((f) => (values[f.name] ?? '').trim() !== '');

  return (
    <form
      className="mt-3 flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (complete) onSave(values);
      }}
    >
      {provider === 'web_search' && (
        <label className="block text-sm font-medium text-slate-700">
          Provider
          <select
            value={values.search_provider}
            onChange={(e) => setValues({ ...values, search_provider: e.target.value })}
            className={FIELD_CLASS}
          >
            {SEARCH_PROVIDERS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {info.fields.map((field) => (
        <label key={field.name} className="block text-sm font-medium text-slate-700">
          {field.label}
          <input
            type={field.secret ? 'password' : 'text'}
            autoComplete="off"
            value={values[field.name] ?? ''}
            onChange={(e) => setValues({ ...values, [field.name]: e.target.value })}
            className={FIELD_CLASS}
          />
        </label>
      ))}
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <button type="submit" disabled={!complete || saving} className={BUTTON_CLASS}>
          {saving ? 'Checking…' : 'Save'}
        </button>
        <button type="button" onClick={onCancel} className={BUTTON_CLASS}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function KeyRow({
  scope,
  entry,
  canEdit,
  mocked,
}: {
  scope: KeySetScope;
  entry: CredentialEntry;
  canEdit: boolean;
  mocked: boolean;
}) {
  const info = PROVIDERS[entry.provider];
  const save = useSaveCredential(scope);
  const remove = useRemoveCredential(scope);
  const [editing, setEditing] = useState(false);
  const busy = save.isPending || remove.isPending;

  return (
    <li className="py-4" data-testid={`key-${entry.provider}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-semibold text-slate-900">{info.label}</p>
          <p className="text-sm text-slate-500">{info.purpose}</p>
          <p className="mt-1 text-sm text-slate-700">
            {mocked ? (
              'Mocked brokerage — no keys needed'
            ) : entry.is_set ? (
              <>
                Set · ends in <span className="font-mono">{entry.hint}</span>
                {entry.search_provider && ` · ${entry.search_provider}`} · {verifyLabel(entry)}
              </>
            ) : (
              <span className="text-amber-700">Not set</span>
            )}
          </p>
        </div>
        {canEdit && !mocked && !editing && (
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => {
                save.reset();
                setEditing(true);
              }}
              className={BUTTON_CLASS}
            >
              {entry.is_set ? 'Replace' : 'Add'}
            </button>
            {entry.is_set && (
              <button
                type="button"
                disabled={busy}
                onClick={() => remove.mutate(entry.provider)}
                className={BUTTON_CLASS}
              >
                Remove
              </button>
            )}
          </div>
        )}
      </div>
      {remove.isError && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {errorMessage(remove.error)}
        </p>
      )}
      {editing && (
        <KeyForm
          provider={entry.provider}
          saving={save.isPending}
          error={save.isError ? errorMessage(save.error) : null}
          onSave={(body) =>
            save.mutate({ provider: entry.provider, body }, { onSuccess: () => setEditing(false) })
          }
          onCancel={() => setEditing(false)}
        />
      )}
    </li>
  );
}

/**
 * Editor for one key set — the signed-in user's own (Settings) or the platform's
 * (Admin page). Shows per provider whether a key is set, its last four characters and
 * when it was verified; keys themselves are never shown or returned. Saving checks
 * the key with the provider first where possible.
 */
export function KeySetCard({
  scope,
  title,
  description,
  canEdit,
  providers,
}: {
  scope: KeySetScope;
  title: string;
  description: string;
  canEdit: boolean;
  /** Providers to list, in order (default: all). */
  providers?: CredentialProvider[];
}) {
  const { data, isPending, isError } = useCredentials(scope);
  const { data: environment } = useEnvironment();
  const mocked = environment?.configured_mode === 'mock';
  const entries = Array.isArray(data)
    ? data.filter((entry) => !providers || providers.includes(entry.provider))
    : [];

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      <p className="mt-1 text-sm text-slate-500">{description}</p>
      {isPending && <p className="mt-3 text-sm text-slate-500">Loading keys…</p>}
      {isError && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          Could not load the keys.
        </p>
      )}
      <ul className="mt-2 divide-y divide-slate-100">
        {entries.map((entry) => (
          <KeyRow
            key={entry.provider}
            scope={scope}
            entry={entry}
            canEdit={canEdit}
            mocked={mocked && entry.provider === 'alpaca'}
          />
        ))}
      </ul>
    </div>
  );
}
