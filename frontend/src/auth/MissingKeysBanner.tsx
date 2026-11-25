import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useEnvironment } from '../api/system';
import { useOwnKeyProviders } from '../api/credentials';
import { MISSING_KEYS_EVENT, type MissingKeysNotice } from './session';

const BANNER_CLASS =
  'mb-4 flex items-start justify-between gap-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900';

/**
 * A dismissible prompt shown when the API refused work because keys are missing
 * (409 `missing_keys`), linking to where they are added: Settings for the user's own
 * keys, the Admin page for the platform's.
 */
export function MissingKeysBanner() {
  const [notice, setNotice] = useState<MissingKeysNotice | null>(null);

  useEffect(() => {
    const show = (event: Event) => setNotice((event as CustomEvent<MissingKeysNotice>).detail);
    window.addEventListener(MISSING_KEYS_EVENT, show);
    return () => window.removeEventListener(MISSING_KEYS_EVENT, show);
  }, []);

  if (!notice) return null;
  return (
    <div role="alert" className={BANNER_CLASS}>
      <span>
        {notice.detail}{' '}
        <Link
          to={notice.platform ? '/admin' : '/settings#keys'}
          className="font-semibold underline"
          onClick={() => setNotice(null)}
        >
          {notice.platform ? 'Open the Admin page' : 'Open Settings'}
        </Link>
      </span>
      <button
        type="button"
        onClick={() => setNotice(null)}
        aria-label="Dismiss"
        className="font-semibold text-amber-900 hover:text-amber-700"
      >
        ×
      </button>
    </div>
  );
}

/**
 * A standing hint while the signed-in user lacks the keys to trade (Alpaca, unless
 * the brokerage is mocked) or to use the AI (neither OpenAI nor Anthropic). Hidden
 * while the keys are unknown and on the Settings page itself.
 */
export function KeysNeededBanner() {
  const providers = useOwnKeyProviders();
  const { data: environment } = useEnvironment();
  const { pathname } = useLocation();
  if (providers === null || pathname.startsWith('/settings')) return null;

  const missing: string[] = [];
  if (environment?.configured_mode !== 'mock' && !providers.has('alpaca')) {
    missing.push('Alpaca (to trade)');
  }
  if (!providers.has('openai') && !providers.has('anthropic')) {
    missing.push('OpenAI or Anthropic (for the AI)');
  }
  if (missing.length === 0) return null;
  return (
    <div role="status" data-testid="keys-needed" className={BANNER_CLASS}>
      <span>
        Cadence is read-only for you until you add your keys: {missing.join(', ')}.{' '}
        <Link to="/settings#keys" className="font-semibold underline">
          Add your keys in Settings
        </Link>
      </span>
    </div>
  );
}
