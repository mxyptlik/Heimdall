import { requireOperator, operatorApi } from '@/lib/operator-session';
import { OperatorForm } from '@/components/operator-form';
import { setBudgetCapAction } from '@/lib/operator-actions';

export const metadata = { title: 'Test budget' };

interface Budget {
  readonly capMinor: string;
  readonly spentMinor: string;
  readonly outstandingMinor: string;
  readonly remainingMinor: string;
  readonly currency: string;
}

/**
 * Paid-test budget (FE073/FE072). Shows the aggregate cap across every paid test
 * call. Changing the cap requires a reason, is audited, and never resets the
 * cumulative spend.
 */
export default async function AdminBudgetPage() {
  const session = await requireOperator();
  const result = await operatorApi<Budget>('/console/v1/operator/budget', { session });
  if (!result.ok) {
    return (
      <>
        <h1>Test budget</h1>
        <div className="heimdall-notice" role="alert">
          {result.message} (HTTP {result.status})
        </div>
      </>
    );
  }
  const budget = result.value;
  return (
    <>
      <h1>Test budget</h1>
      <section className="heimdall-card" aria-labelledby="cap-heading">
        <h2 id="cap-heading">Aggregate paid-test budget</h2>
        <dl>
          <dt>Cap</dt>
          <dd>
            {budget.capMinor} {budget.currency} minor units
          </dd>
          <dt>Confirmed spend</dt>
          <dd>
            {budget.spentMinor} {budget.currency} minor units
          </dd>
          <dt>Outstanding reservations</dt>
          <dd>
            {budget.outstandingMinor} {budget.currency} minor units
          </dd>
          <dt>Remaining</dt>
          <dd>
            {budget.remainingMinor} {budget.currency} minor units
          </dd>
        </dl>
        <p id="budget-units">
          Amounts are exact API minor units, including fractional minor units. For USD, 100 minor
          units equal USD 1: enter 200 for a USD 2 cap. Stored values are shown without conversion
          or rounding.
        </p>
        <p>
          This single cap covers provider, classifier and evaluation calls{' '}
          <strong>and retries</strong>. A call whose worst-case cost cannot be bounded is refused
          rather than guessed, and an uncertain outcome keeps its reservation so a crash cannot
          restore budget.
        </p>
      </section>
      <section className="heimdall-card" aria-labelledby="change-cap-heading">
        <h2 id="change-cap-heading">Change the cap</h2>
        <OperatorForm action={setBudgetCapAction} fields={{}} submitLabel="Set cap">
          <div className="heimdall-field">
            <label htmlFor="cap-minor">New cap ({budget.currency} minor units)</label>
            <input
              id="cap-minor"
              name="capMinor"
              inputMode="decimal"
              pattern="[0-9]+([.][0-9]{1,9})?"
              aria-describedby="budget-units"
              defaultValue={budget.capMinor}
              required
            />
          </div>
          <div className="heimdall-field">
            <label htmlFor="cap-reason">Reason (required, audited)</label>
            <input id="cap-reason" name="reason" required minLength={4} maxLength={300} />
          </div>
        </OperatorForm>
        <p role="status">
          Changing the cap does not reset cumulative spend and does not purchase any infrastructure.
        </p>
      </section>
    </>
  );
}
