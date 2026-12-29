import type { AutomaticUpdate } from '../../types/api';

/** The duration as shown for every run, or an em dash while the update is running. */
export function formatUpdateDuration(update: AutomaticUpdate): string {
  if (update.finished_at === null) return '—';
  return `${Date.parse(update.finished_at) - Date.parse(update.started_at)} ms`;
}
