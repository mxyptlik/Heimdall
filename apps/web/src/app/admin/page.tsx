import { requireOperator, operatorApi } from '@/lib/operator-session';

export const metadata = { title: 'Platform overview' };

interface Overview {
  readonly budget: {
    readonly capMinor: string;
    readonly spentMinor: string;
    readonly outstandingMinor: string;
    readonly remainingMinor: string;
    readonly currency: string;
  };
  readonly registrationMode: string;
  readonly allowlistCount: number;
  readonly checkedAt: string;
}

/**
 * Operator overview (FE072). Shows only real, database-backed figures. A fresh
 * install reports the stored cap in the API's exact minor units — no fabricated
 * users, revenue or request volumes are inserted to make charts look populated.
 */
export default async function AdminOverviewPage() {
  const session = await requireOperator();
  const result = await operatorApi<Overview>('/console/v1/operator/overview', { session });
  if (!result.ok) {
    return (
      <>
        <h1>Platform overview</h1>
        <div className="heimdall-notice" role="alert">
          {result.message} (HTTP {result.status})
        </div>
      </>
    );
  }
  const { budget, registrationMode, allowlistCount, checkedAt } = result.value;
  return (
    <>
      <h1>Platform overview</h1>
      <p role="status">
        Checked {new Date(checkedAt).toISOString().replace('T', ' ').slice(0, 19)}
      </p>
      <section className="heimdall-card" aria-labelledby="budget-heading">
        <h2 id="budget-heading">Paid-test budget</h2>
        <dl>
          <dt>Aggregate cap</dt>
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
        <p>Amounts use the API's minor units. For USD, 200 minor units equal USD 2.</p>
        <p>
          Confirmed spend and outstanding reservations both count against the cap. Spend is never
          reset silently and never fabricated.
        </p>
      </section>
      <section className="heimdall-card" aria-labelledby="admission-heading">
        <h2 id="admission-heading">Registration</h2>
        <p role="status">
          Mode: <strong>{registrationMode}</strong> · allowlisted addresses:{' '}
          <strong>{allowlistCount}</strong>
        </p>
        <p>
          Default is invite-only. An email match never grants authority, and OAuth cannot bypass the
          gate.
        </p>
      </section>
      <section className="heimdall-card" aria-labelledby="figures-heading">
        <h2 id="figures-heading">Users, tenants and requests</h2>
        <p role="status">
          Not yet projected. These figures are intentionally absent rather than filled with
          placeholder values — no fabricated production activity appears in this dashboard.
        </p>
      </section>
    </>
  );
}
