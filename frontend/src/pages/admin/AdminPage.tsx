import { useEffect, useRef, useState } from 'react';
import { QueryErrorState } from '../../components/QueryErrorState';
import { useAdminSettings, useSetRecommenderModel } from '../../api/admin';
import { useHasRole } from '../../auth/useRoles';
import { BUTTON_CLASS, Card } from '../../components/Card';
import { KeySetCard } from '../../components/KeySetCard';
import { modelDisplayName } from '../../components/ModelPicker';

/**
 * The model platform AI features use when no model is chosen per call (asset
 * recommendations, the universe evaluation, bot summaries). Admins only; the deployment's
 * `RECOMMENDER_MODEL` applies until one is saved here.
 */
function RecommenderModelCard() {
  const { data, isPending, isError, error, refetch, isFetching } = useAdminSettings();
  const save = useSetRecommenderModel();
  const [choice, setChoice] = useState<string | null>(null);

  const wrapperRef = useRef<HTMLDivElement>(null);
  const arrivedByLink = useRef(window.location.hash === '#recommender-model');
  const [savedName, setSavedName] = useState<string | null>(null);

  useEffect(() => {
    // Arriving from the Health warning: bring the card into view once, and move focus to it.
    if (data && arrivedByLink.current) {
      arrivedByLink.current = false;
      wrapperRef.current?.scrollIntoView?.();
      wrapperRef.current?.focus();
    }
  }, [data]);

  const current = data?.recommender_model ?? '';
  const selected = choice ?? current;
  const options = (data?.models ?? []).filter((m) => !m.retired);

  return (
    <div id="recommender-model" ref={wrapperRef} tabIndex={-1} className="scroll-mt-4 outline-none">
      <Card title="Recommender model">
        <div className="flex flex-col gap-3 p-4">
          {isPending && (
            <p role="status" aria-live="polite" className="text-sm text-slate-500">
              Loading the model setting…
            </p>
          )}
          {isError && (
            <QueryErrorState
              title="Model setting unavailable"
              error={error}
              onRetry={() => void refetch()}
              retrying={isFetching}
            />
          )}
          {data && (
            <>
              <p className="text-sm text-slate-600" data-testid="recommender-current">
                Current: <span className="font-medium text-slate-900">
                  {modelDisplayName(data.recommender_model, data.models)}
                </span>{' '}
                ({data.recommender_model_source === 'setting'
                  ? 'set in Admin'
                  : 'deployment default'})
              </p>
              {data.recommender_model_retired && (
                <div
                  role="alert"
                  className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800"
                >
                  This model is retired by the provider. Asset recommendations, the universe
                  evaluation and bot summaries fail until you choose another model below
                  and save.
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor="recommender-model-select" className="text-sm text-slate-600">
                  Model
                </label>
                <select
                  id="recommender-model-select"
                  className="rounded border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900 disabled:cursor-not-allowed disabled:opacity-60"
                  value={options.some((m) => m.id === selected) ? selected : ''}
                  disabled={save.isPending}
                  onChange={(e) => {
                    setChoice(e.target.value);
                    setSavedName(null);
                    save.reset();
                  }}
                >
                  {!options.some((m) => m.id === selected) && (
                    <option value="" disabled>
                      Choose a model…
                    </option>
                  )}
                  {options.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className={
                    data.recommender_model_retired
                      ? 'rounded bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-60'
                      : BUTTON_CLASS
                  }
                  disabled={save.isPending || !selected || selected === current}
                  onClick={() =>
                    save.mutate(selected, {
                      onSuccess: (saved) => {
                        setSavedName(
                          modelDisplayName(saved.recommender_model, saved.models),
                        );
                        setChoice(null);
                      },
                    })
                  }
                >
                  {save.isPending ? 'Saving…' : 'Save'}
                </button>
              </div>
              <p className="text-xs text-slate-500">
                Saving does not check provider access: the model must be mapped in the LiteLLM
                gateway and have an API key for each user.
              </p>
              <p role="status" aria-live="polite" className="min-h-4 text-xs text-emerald-700">
                {savedName && choice === null && !save.isPending
                  ? `Model changed to ${savedName}.`
                  : ''}
              </p>
              {save.isError && (
                <p role="alert" className="text-sm text-red-700">
                  Could not save the model. Check your connection and try again.
                </p>
              )}
            </>
          )}
        </div>
      </Card>
    </div>
  );
}

/** Admin — platform settings only: the recommender model and the platform keys shared jobs run on. */
export function AdminPage() {
  const isAdmin = useHasRole('admin');
  return (
    <section className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Admin</h1>
        <p className="mt-1 text-sm text-slate-500">
          Platform settings: the recommender model and the platform keys shared jobs run
          on.
        </p>
      </div>

      {isAdmin && <RecommenderModelCard />}

      <KeySetCard
        scope="platform"
        title="Platform keys"
        description="Shared jobs run on these keys: the universe evaluation, asset recommendations, asset lookups, bot summaries and the market clock for scheduled jobs. Users' portfolios and bots never use them."
        canEdit
        providers={['openai', 'anthropic', 'web_search', 'alpaca']}
      />
    </section>
  );
}

export default AdminPage;
