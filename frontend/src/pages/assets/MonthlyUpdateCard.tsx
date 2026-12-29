import { useState } from 'react';
import type { ReactNode } from 'react';
import axios from 'axios';
import { useSetAssetPinned } from '../../api/assets';
import { describeRequestError } from '../../api/errors';
import { useSetUniverseTarget, useUniversePreview, useUniverseState } from '../../api/universe';
import { RequireRole } from '../../auth/RequireRole';
import { BUTTON_CLASS, Card } from '../../components/Card';
import { ChangedStockText } from '../../components/ChangedStockText';
import { LastUpdateSummary } from '../../components/LastUpdateSummary';
import { QueryErrorState } from '../../components/QueryErrorState';
import type {
  ChangedStock,
  UniversePreview,
  UniverseSectorPreview,
  UniverseState,
  UniverseUpdate,
} from '../../types/api';

/** Allowed target number of stocks; the backend enforces the same range. */
const MIN_STOCKS = 55;
const MAX_STOCKS = 400;

/** The entered number, or `null` unless it is a whole number in the allowed range. */
function parseTarget(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  const stocks = Number(text);
  return stocks >= MIN_STOCKS && stocks <= MAX_STOCKS ? stocks : null;
}

/** Why there is no preview; a 503 names the index list that is unavailable. */
function previewErrorMessage(error: unknown): string {
  if (axios.isAxiosError<{ readonly detail?: unknown } | undefined>(error)) {
    const detail = error.response?.data?.detail;
    if (error.response?.status === 503 && typeof detail === 'string') return detail;
  }
  return describeRequestError(error).message;
}

function LastUpdate({ update }: { readonly update: UniverseUpdate | null }) {
  if (update === null) {
    return <p className="text-sm text-slate-500">The universe has not been updated yet.</p>;
  }
  return (
    <LastUpdateSummary
      update={update}
      changes={`${update.added.length} added, ${update.removed.length} removed, ${update.moved.length} moved from the watchlist.`}
      detailPath={`/runs/universe/${update.id}`}
    />
  );
}

function PreviewList<Stock extends ChangedStock>({
  title,
  stocks,
  renderActions,
}: {
  readonly title: string;
  readonly stocks: readonly Stock[];
  readonly renderActions?: (stock: Stock) => ReactNode;
}) {
  return (
    <section>
      <h4 className="text-sm font-semibold text-slate-900">
        {title} ({stocks.length})
      </h4>
      {stocks.length === 0 ? (
        <p className="mt-1 text-sm text-slate-500">None.</p>
      ) : (
        <ul
          aria-label={title}
          className="mt-1 max-h-72 divide-y divide-slate-100 overflow-y-auto text-sm"
        >
          {stocks.map((stock) => (
            <li key={stock.ticker} className="flex items-start justify-between gap-3 py-2">
              <div className="min-w-0">
                <ChangedStockText stock={stock} />
              </div>
              {renderActions?.(stock)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function SectorTable({ sectors }: { readonly sectors: readonly UniverseSectorPreview[] }) {
  return (
    <table className="w-full max-w-xl text-sm">
      <caption className="pb-1 text-left text-sm font-semibold text-slate-900">
        Stocks per sector
      </caption>
      <thead>
        <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
          <th scope="col" className="py-1 text-left font-semibold">Sector</th>
          <th scope="col" className="py-1 pl-3 text-right font-semibold">Now</th>
          <th scope="col" className="py-1 pl-3 text-right font-semibold">After</th>
          <th scope="col" className="py-1 pl-3 text-right font-semibold">Goal</th>
        </tr>
      </thead>
      <tbody className="tabular-nums text-slate-700">
        {sectors.map((sector) => (
          <tr key={sector.sector} className="border-b border-slate-100">
            <th scope="row" className="py-1 text-left font-normal">{sector.sector}</th>
            <td className="py-1 pl-3 text-right">{sector.current}</td>
            <td className="py-1 pl-3 text-right">{sector.planned}</td>
            <td className="py-1 pl-3 text-right">{sector.share}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Preview({ preview }: { readonly preview: UniversePreview }) {
  const pin = useSetAssetPinned();
  return (
    <div className="flex flex-col gap-4 rounded border border-slate-200 bg-slate-50 p-4">
      <div>
        <h3 className="text-sm font-semibold text-slate-900">
          Preview for {preview.target_stocks} stocks
        </h3>
        <p className="mt-1 text-sm text-slate-700">
          The next update brings the universe from {preview.current_stocks} to{' '}
          {preview.planned_stocks} stocks.
          {preview.planned_stocks > preview.target_stocks &&
            ' Sectors above their goal are trimmed slowly, over several updates, and pinned stocks outside the index come on top of the target.'}
        </p>
      </div>
      <SectorTable sectors={preview.sectors} />
      {pin.isError && (
        <p role="alert" className="text-sm text-red-700">
          Could not keep the stock. {describeRequestError(pin.error).message}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-3">
        <PreviewList
          title="To remove"
          stocks={preview.removed}
          renderActions={(stock) => (
            <div className="flex shrink-0 flex-col items-end gap-1">
              <button
                type="button"
                className={BUTTON_CLASS}
                disabled={pin.isPending}
                aria-label={`Keep ${stock.ticker}`}
                onClick={() => pin.mutate({ id: stock.asset_id, isPinned: true })}
              >
                Keep
              </button>
              {stock.portfolios > 0 && (
                <span className="text-xs text-amber-800">
                  Held by {stock.portfolios}{' '}
                  {stock.portfolios === 1 ? 'portfolio' : 'portfolios'}
                </span>
              )}
            </div>
          )}
        />
        <PreviewList title="To add" stocks={preview.added} />
        <PreviewList title="To move from the watchlist" stocks={preview.moved} />
      </div>
      <p className="text-sm text-slate-500">
        A stock to add is replaced by the next largest one of its sector if it turns out not to be
        eligible. A stock you keep is pinned; you can unpin it on its page.
      </p>
    </div>
  );
}

function TargetForm({ state }: { readonly state: UniverseState }) {
  const save = useSetUniverseTarget();
  const [entered, setEntered] = useState<string | null>(null);
  const [previewedTarget, setPreviewedTarget] = useState<number | null>(null);

  const text = entered ?? String(state.target_stocks ?? '');
  const target = parseTarget(text);
  const preview = useUniversePreview(target === previewedTarget ? previewedTarget : null);
  const canSave =
    target !== null &&
    target === previewedTarget &&
    target !== state.target_stocks &&
    preview.isSuccess &&
    !preview.isFetching &&
    !save.isPending;

  const showPreview = () => {
    if (target === null) return;
    if (target === previewedTarget) void preview.refetch();
    else setPreviewedTarget(target);
  };
  const submit = (next: number | null) => {
    save.mutate(next, {
      onSuccess: () => {
        setEntered(null);
        setPreviewedTarget(null);
      },
    });
  };

  return (
    <div className="flex flex-col gap-3">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          showPreview();
        }}
        className="flex flex-wrap items-center gap-2"
      >
        <label htmlFor="universe-target" className="text-sm text-slate-600">
          Target number of stocks
        </label>
        <input
          id="universe-target"
          type="number"
          min={MIN_STOCKS}
          max={MAX_STOCKS}
          step={1}
          value={text}
          disabled={save.isPending}
          onChange={(event) => {
            setEntered(event.target.value);
            save.reset();
          }}
          className="w-20 rounded border border-slate-300 px-2 py-1.5 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500 disabled:opacity-60"
        />
        <button
          type="submit"
          className={BUTTON_CLASS}
          disabled={target === null || preview.isFetching || save.isPending}
        >
          {preview.isFetching ? 'Loading preview…' : 'Preview'}
        </button>
        <button
          type="button"
          className={BUTTON_CLASS}
          disabled={!canSave}
          onClick={() => submit(target)}
        >
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        {state.target_stocks !== null && (
          <button
            type="button"
            className={BUTTON_CLASS}
            disabled={save.isPending}
            onClick={() => submit(null)}
          >
            Turn off
          </button>
        )}
      </form>
      <p aria-live="polite" className="text-sm text-slate-600">
        {target === null
          ? `Enter a whole number from ${MIN_STOCKS} to ${MAX_STOCKS}.`
          : 'Look at the preview before you save a new target.'}
      </p>
      {save.isError && (
        <p role="alert" className="text-sm text-red-700">
          Could not save the target. {describeRequestError(save.error).message}
        </p>
      )}
      {preview.isError && (
        <p role="alert" className="text-sm text-red-700">
          Could not load the preview. {previewErrorMessage(preview.error)}
        </p>
      )}
      {preview.isSuccess && <Preview preview={preview.data} />}
    </div>
  );
}

/** The automatic monthly update of the universe: its index, target, last result and setting. */
export function MonthlyUpdateCard() {
  const { data: state, isPending, isError, error, refetch, isFetching } = useUniverseState();
  return (
    <Card title="Monthly update">
      <div className="flex flex-col gap-4 p-4">
        {isPending && (
          <p role="status" className="text-sm text-slate-500">
            Loading the monthly update…
          </p>
        )}
        {isError && (
          <QueryErrorState
            title="Monthly update unavailable"
            error={error}
            onRetry={() => void refetch()}
            retrying={isFetching}
          />
        )}
        {state && (
          <>
            <div className="text-sm text-slate-700">
              <p>
                Baseline index:{' '}
                <span className="font-semibold text-slate-900">{state.baseline_index}</span>
              </p>
              <p className="mt-1">
                {state.target_stocks === null
                  ? 'The monthly update is off.'
                  : `Target: ${state.target_stocks} stocks, split among the sectors like the index.`}{' '}
                Current number: {state.current_stocks} stocks.
              </p>
            </div>
            <p className="text-sm text-amber-800">
              Portfolios sell removed stocks right away, whatever their rebalance schedule. A new
              target takes effect within one trading day, or at the start of next month if this
              month&apos;s update has already succeeded.
            </p>
            <RequireRole role="admin">
              <TargetForm state={state} />
            </RequireRole>
            <LastUpdate update={state.last_update} />
          </>
        )}
      </div>
    </Card>
  );
}
