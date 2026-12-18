import { useBotSessions } from '../../api/bots';
import { DEFAULT_SESSIONS_PARAMS, useSessions } from '../../api/paperTrading';

export interface OwnerOption {
  kind: 'ai_session' | 'bot';
  id: string;
  label: string;
}

/** The caller's own portfolios and bots (archived included), for owner pickers and filters. */
export function useOwnOwners(): { portfolios: OwnerOption[]; bots: OwnerOption[] } {
  const sessions = useSessions({ ...DEFAULT_SESSIONS_PARAMS, includeArchived: true });
  const bots = useBotSessions(true);
  return {
    portfolios: (sessions.data?.items ?? []).map((s) => ({
      kind: 'ai_session',
      id: s.id,
      label: s.portfolio_name ?? s.strategy_key,
    })),
    bots: (bots.data?.items ?? []).map((b) => ({
      kind: 'bot',
      id: b.id,
      label: b.display_name,
    })),
  };
}
