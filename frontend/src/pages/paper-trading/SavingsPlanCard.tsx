import { useState, type FormEvent } from 'react';
import {
  useCreateSavingsPlan,
  useDeleteSavingsPlan,
  useSavingsPlanPayments,
  useUpdateSavingsPlan,
} from '../../api/savingsPlans';
import { SavingsPlanFields } from '../../components/SavingsPlanFields';
import { formatCurrency } from '../../lib/format';
import {
  EMPTY_SAVINGS_PLAN_DRAFT,
  describeSchedule,
  draftToInput,
  planToDraft,
  type SavingsPlanDraft,
} from '../../lib/savingsPlan';
import type {
  PaperTradingSession,
  SavingsPlan,
  SavingsPlanPaymentOutcome,
} from '../../types/api';

/** Strategy key of AI-managed sessions; only they can have a savings plan. */
const AI_STRATEGY_KEY = 'ai_buy_hold';

const OUTCOME_LABELS: Record<SavingsPlanPaymentOutcome, string> = {
  booked: 'Booked',
  skipped_insufficient_capital: 'Skipped — not enough free capital in the account',
};

const OUTCOME_STYLES: Record<SavingsPlanPaymentOutcome, string> = {
  booked: 'text-emerald-800',
  skipped_insufficient_capital: 'text-amber-800',
};

const PRIMARY_BUTTON =
  'rounded bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60';
const SECONDARY_BUTTON =
  'rounded border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60';

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="text-sm text-slate-900">{value}</dd>
    </div>
  );
}

/** The plan form for set-up and edit; saves a valid draft through `onSave`. */
function PlanForm({
  initial,
  saveLabel,
  pending,
  failed,
  onSave,
  onCancel,
}: {
  initial: SavingsPlanDraft;
  saveLabel: string;
  pending: boolean;
  failed: boolean;
  onSave: (draft: SavingsPlanDraft) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  const valid = draftToInput(draft) !== null;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (valid && !pending) onSave(draft);
  }

  return (
    <form onSubmit={handleSubmit} className="mt-4 flex max-w-sm flex-col gap-3">
      <SavingsPlanFields
        idPrefix="session-savings-plan"
        value={draft}
        onChange={setDraft}
        disabled={pending}
      />
      <div className="flex gap-2">
        <button type="submit" className={PRIMARY_BUTTON} disabled={!valid || pending}>
          {saveLabel}
        </button>
        <button type="button" className={SECONDARY_BUTTON} onClick={onCancel}>
          Cancel
        </button>
      </div>
      {failed && (
        <p role="alert" className="text-xs text-red-700">
          Could not save the savings plan.
        </p>
      )}
    </form>
  );
}

function PlanDetails({
  sessionId,
  plan,
  canEdit,
  closed,
}: {
  sessionId: string;
  plan: SavingsPlan;
  canEdit: boolean;
  closed: boolean;
}) {
  const update = useUpdateSavingsPlan(sessionId);
  const remove = useDeleteSavingsPlan(sessionId);
  const [editing, setEditing] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const pending = update.isPending || remove.isPending;

  function setActive(active: boolean) {
    const input = draftToInput(planToDraft(plan));
    if (input) update.mutate({ ...input, active });
  }

  if (editing) {
    return (
      <PlanForm
        initial={planToDraft(plan)}
        saveLabel="Save changes"
        pending={update.isPending}
        failed={update.isError}
        onCancel={() => setEditing(false)}
        onSave={(draft) => {
          const input = draftToInput(draft);
          if (input) {
            update.mutate(
              { ...input, active: plan.active },
              { onSuccess: () => setEditing(false) },
            );
          }
        }}
      />
    );
  }

  const nextPayment = !closed && plan.active ? plan.next_payment_date : '—';
  return (
    <>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Fact label="Schedule" value={describeSchedule(plan)} />
        <Fact label="Amount" value={formatCurrency(plan.amount)} />
        <Fact label="Status" value={plan.active ? 'Active' : 'Paused'} />
        <Fact label="Next payment" value={nextPayment} />
      </dl>
      {canEdit && (
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            className={SECONDARY_BUTTON}
            disabled={pending}
            onClick={() => setEditing(true)}
          >
            Edit
          </button>
          <button
            type="button"
            className={SECONDARY_BUTTON}
            disabled={pending}
            onClick={() => setActive(!plan.active)}
          >
            {plan.active ? 'Pause' : 'Resume'}
          </button>
          <button
            type="button"
            className={SECONDARY_BUTTON}
            disabled={pending}
            onClick={() => setConfirmingRemove(true)}
          >
            Remove
          </button>
        </div>
      )}
      {confirmingRemove && (
        <div
          role="alertdialog"
          aria-label="Confirm removing the savings plan"
          className="mt-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
        >
          <p>Remove this savings plan? No further payments will be made. Past payments are kept.</p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              className="rounded bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700"
              onClick={() => {
                remove.mutate();
                setConfirmingRemove(false);
              }}
            >
              Remove plan
            </button>
            <button
              type="button"
              className={SECONDARY_BUTTON}
              onClick={() => setConfirmingRemove(false)}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {(update.isError || remove.isError) && (
        <p role="alert" className="mt-2 text-xs text-red-700">
          Could not update the savings plan.
        </p>
      )}
    </>
  );
}

function RecentPayments({ sessionId }: { sessionId: string }) {
  const { data: payments, isError } = useSavingsPlanPayments(sessionId);
  if (isError) {
    return (
      <p role="alert" className="mt-4 text-xs text-red-700">
        Could not load the payments.
      </p>
    );
  }
  if (!Array.isArray(payments) || payments.length === 0) return null;
  return (
    <div className="mt-5">
      <h3 className="text-sm font-semibold text-slate-900">Recent payments</h3>
      <table className="mt-2 w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th className="py-1 pr-4 font-semibold">Date</th>
            <th className="py-1 pr-4 font-semibold">Amount</th>
            <th className="py-1 font-semibold">Outcome</th>
          </tr>
        </thead>
        <tbody>
          {payments.map((p) => (
            <tr key={p.id} className="border-t border-slate-100">
              <td className="py-1 pr-4 text-slate-900">{p.payment_date}</td>
              <td className="py-1 pr-4 text-slate-900">{formatCurrency(p.amount)}</td>
              <td className={`py-1 ${OUTCOME_STYLES[p.outcome] ?? 'text-slate-700'}`}>
                {OUTCOME_LABELS[p.outcome] ?? p.outcome}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The AI portfolio's recurring contribution: its schedule, recent payments and,
 * for the owning trader on a running portfolio, set up / edit / pause / remove.
 */
export function SavingsPlanCard({
  session,
  canAct,
}: {
  session: PaperTradingSession;
  /** Trader role and ownership. */
  canAct: boolean;
}) {
  const create = useCreateSavingsPlan(session.id);
  const [settingUp, setSettingUp] = useState(false);
  if (session.strategy_key !== AI_STRATEGY_KEY) return null;

  const closed = session.status === 'stopped' || session.archived_at != null;
  const canEdit = canAct && !closed;
  const plan = session.savings_plan ?? null;

  return (
    <section
      aria-labelledby="savings-plan-heading"
      className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
    >
      <h2 id="savings-plan-heading" className="text-lg font-semibold text-slate-900">
        Savings plan
      </h2>
      <p className="mt-1 text-xs text-slate-500">
        Each payment is added to the portfolio as cash and invested at its next
        scheduled rebalance.
      </p>
      {closed && (
        <p className="mt-2 text-sm text-slate-600">
          This portfolio is {session.status === 'stopped' ? 'stopped' : 'archived'}; no
          further payments will be made.
        </p>
      )}

      {plan ? (
        <PlanDetails sessionId={session.id} plan={plan} canEdit={canEdit} closed={closed} />
      ) : settingUp && canEdit ? (
        <PlanForm
          initial={EMPTY_SAVINGS_PLAN_DRAFT}
          saveLabel="Save plan"
          pending={create.isPending}
          failed={create.isError}
          onCancel={() => setSettingUp(false)}
          onSave={(draft) => {
            const input = draftToInput(draft);
            if (input) create.mutate(input, { onSuccess: () => setSettingUp(false) });
          }}
        />
      ) : (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <p className="text-sm text-slate-500">No savings plan.</p>
          {canEdit && (
            <button
              type="button"
              className={PRIMARY_BUTTON}
              onClick={() => setSettingUp(true)}
            >
              Set up savings plan
            </button>
          )}
        </div>
      )}

      <RecentPayments sessionId={session.id} />
    </section>
  );
}
