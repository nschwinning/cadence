import { KeySetCard } from '../../components/KeySetCard';
import { useHasRole } from '../../auth/useRoles';

/**
 * Settings — the signed-in user's own API keys. Every portfolio, bot and orchestrator
 * of the user trades and calls the AI with these keys only; without them Cadence is
 * read-only for the user. Viewers see the status but cannot change keys.
 */
export function SettingsPage() {
  const canEdit = useHasRole('trader');
  return (
    <section className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Settings</h1>
        <p className="mt-1 text-sm text-slate-500">
          Your own keys. Cadence trades and runs the AI for your portfolios, bots and
          orchestrators with these keys only.
        </p>
      </div>
      <div id="keys">
        <KeySetCard
          scope="mine"
          title="API keys"
          description="Alpaca is needed to trade; OpenAI or Anthropic for the AI (each model needs its provider's key); a web-search key for AI research; Pushover for notifications. Keys are encrypted and never shown again — only their last four characters."
          canEdit={canEdit}
        />
      </div>
    </section>
  );
}

export default SettingsPage;
