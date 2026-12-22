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
  /** Live database counts. Absent when the gateway could not read them. */
  readonly counts?: {
    readonly accounts: number;
    readonly workspaces: number;
    readonly applications: number;
    readonly activeKeys: number;
    readonly requests24h: number;
  };
  readonly checkedAt: string;
}

/**
 * Operator overview (FE072). Every figure is a live database count or a stored
 * value — there are no projections, estimates or placeholders, and a section whose
 * source is unavailable says so rather than showing a zero that would read as
 * measured.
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
  const { budget, registrationMode, allowlistCount, counts, checkedAt } = result.value;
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
        <h2 id="figures-heading">Platform activity</h2>
        {counts ? (
          <dl>
            <dt>Accounts</dt>
            <dd>{counts.accounts.toLocaleString()}</dd>
            <dt>Active workspaces</dt>
            <dd>{counts.workspaces.toLocaleString()}</dd>
            <dt>Active applications</dt>
            <dd>{counts.applications.toLocaleString()}</dd>
            <dt>Active API keys</dt>
            <dd>{counts.activeKeys.toLocaleString()}</dd>
            <dt>Requests, last 24 hours</dt>
            <dd>{counts.requests24h.toLocaleString()}</dd>
          </dl>
        ) : (
          <p role="status">
            Counts are temporarily unavailable. They are read live from the database, so this
            section reports nothing rather than a stale or estimated figure.
          </p>
        )}
      </section>
    </>
  );
}
