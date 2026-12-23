import { Outlet } from 'react-router-dom';
import { useEnvironment } from '../../api/system';

/** Renders the backtest routes only in a deployment that offers them. */
export function BacktestsGate() {
  const { data: environment } = useEnvironment();
  if (environment?.backtests_enabled) return <Outlet />;
  return (
    <section className="flex flex-col gap-2">
      <h1 className="text-2xl font-bold tracking-tight text-slate-900">Backtests</h1>
      <p role="status" className="text-slate-600">
        Backtests are not available here.
      </p>
    </section>
  );
}
