export const CARD_CLASS = 'rounded-lg border border-slate-200 bg-white shadow-sm';
export const TH_CLASS =
  'px-4 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-500';
export const BUTTON_CLASS =
  'rounded border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60';
export const DANGER_BUTTON_CLASS =
  'rounded bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-60';

/** A titled card section. */
export function Card({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className={CARD_CLASS}>
      <div className="flex items-center justify-between gap-3 border-b border-slate-200 p-4">
        <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
        {actions}
      </div>
      {children}
    </div>
  );
}
