import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { updateLimitAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Usage', alternates: { canonical: '/console/usage' } };

interface UsageLine {
  readonly dimension: string;
  readonly key: string | null;
  readonly requests: number;
  readonly inputTokens: number | null;
  readonly outputTokens: number | null;
  readonly estimatedMinor: string | null;
  readonly reservedMinor: string | null;
  readonly confirmedMinor: string | null;
  readonly uncertainMinor: string | null;
  readonly classifierMinor: string | null;
  readonly currency: string | null;
}

interface UsageSummary {
  readonly from: string;
  readonly to: string;
  readonly timezone: string;
  readonly currency: string;
  readonly lines: readonly UsageLine[];
  readonly unknownCostRequests: number;
  readonly byFunding: Readonly<Record<string, string | null>>;
  readonly demoBalanceMinor: string | null;
  readonly demoNotice: string | null;
}

function minor(value: string | null): string {
  return value === null ? '—' : value;
}

/**
 * Usage (FE045). Estimated, reserved, confirmed and uncertain spend are separate
 * columns — never merged into one total — and a request with no cost evidence is
 * counted as unknown rather than zero. The demo balance is shown in its own
 * labelled panel so it can never read as a real budget.
 */
export default async function UsagePage({
  searchParams,
}: {
  searchParams: Promise<{
    workspace?: string;
    from?: string;
    to?: string;
    dimension?: string;
    applicationId?: string;
  }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<UsageSummary>(params.workspace, async (ctx) => {
    const summary = await consoleApi<UsageSummary>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/usage?${new URLSearchParams({ ...(params.from ? { from: params.from } : {}), ...(params.to ? { to: params.to } : {}), ...(params.dimension ? { dimension: params.dimension } : {}), ...(params.applicationId ? { applicationId: params.applicationId } : {}) }).toString()}`,
      { cookieHeader: ctx.cookieHeader },
    );
    return summary;
  });
  if (page === null) redirect('/signin?returnTo=/console/usage');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Usage</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const summary = page.data;
  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Usage</h1>
      <p className="heimdall-lede">
        Understand request volume and reported costs. Estimates, reservations, confirmed costs and
        uncertain amounts remain separate.
      </p>
      <form method="get" className="heimdall-inline-form" aria-label="Filter usage">
        <input type="hidden" name="workspace" value={page.activeWorkspaceId ?? ''} />
        <div className="heimdall-field">
          <label htmlFor="usage-from">From (UTC)</label>
          <input id="usage-from" name="from" type="date" defaultValue={params.from ?? ''} />
        </div>
        <div className="heimdall-field">
          <label htmlFor="usage-to">To (UTC)</label>
          <input id="usage-to" name="to" type="date" defaultValue={params.to ?? ''} />
        </div>
        <div className="heimdall-field">
          <label htmlFor="usage-dimension">Group by</label>
          <select id="usage-dimension" name="dimension" defaultValue={params.dimension ?? 'model'}>
            <option value="model">Model</option>
            <option value="application">Application</option>
            <option value="key">API key</option>
            <option value="day">Day</option>
          </select>
        </div>
        <div className="heimdall-field">
          <label htmlFor="usage-app">Application ID (optional)</label>
          <input id="usage-app" name="applicationId" defaultValue={params.applicationId ?? ''} />
        </div>
        <button type="submit">Apply filters</button>
      </form>
      <p>
        Amounts retain the API's exact decimal strings and reported currency. No exchange rate or
        rounding to whole cents is applied.
      </p>
      {!summary || summary.lines.length === 0 ? (
        <section className="heimdall-card">
          <h2>No usage recorded</h2>
          <p>
            {summary
              ? `${summary.from.slice(0, 10)} to ${summary.to.slice(0, 10)} (${summary.timezone}) shows no requests.`
              : 'Usage is unavailable.'}
          </p>
          <p>A request made with a valid key will appear here.</p>
        </section>
      ) : (
        <>
          <p role="status">
            {summary.from.slice(0, 10)} to {summary.to.slice(0, 10)} ({summary.timezone}),{' '}
            {summary.currency}. {summary.unknownCostRequests} request(s) had no cost evidence and
            are counted as unknown, not zero.
          </p>
          <table tabIndex={0}>
            <caption>Usage by {summary.lines[0]?.dimension ?? 'model'} (minor units)</caption>
            <thead>
              <tr>
                <th scope="col">Key</th>
                <th scope="col">Requests</th>
                <th scope="col">Input tokens</th>
                <th scope="col">Output tokens</th>
                <th scope="col">Estimated</th>
                <th scope="col">Reserved</th>
                <th scope="col">Confirmed</th>
                <th scope="col">Uncertain</th>
              </tr>
            </thead>
            <tbody>
              {summary.lines.map((line) => (
                <tr key={`${line.dimension}:${line.key ?? ''}`}>
                  <td>{line.key ?? '—'}</td>
                  <td>{line.requests}</td>
                  <td>{line.inputTokens === null ? '—' : line.inputTokens.toLocaleString()}</td>
                  <td>{line.outputTokens === null ? '—' : line.outputTokens.toLocaleString()}</td>
                  <td>{minor(line.estimatedMinor)}</td>
                  <td>{minor(line.reservedMinor)}</td>
                  <td>{minor(line.confirmedMinor)}</td>
                  <td>{minor(line.uncertainMinor)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <section className="heimdall-card" aria-labelledby="funding-heading">
            <h2 id="funding-heading">By funding source</h2>
            <dl>
              <dt>Customer key (BYOK)</dt>
              <dd>{minor(summary.byFunding['byok'] ?? null)}</dd>
              <dt>Platform-funded</dt>
              <dd>{minor(summary.byFunding['platform'] ?? null)}</dd>
              <dt>Classifier</dt>
              <dd>{minor(summary.byFunding['classifier'] ?? null)}</dd>
            </dl>
          </section>
        </>
      )}
      {summary?.demoBalanceMinor !== null && summary?.demoBalanceMinor !== undefined ? (
        <section className="heimdall-card" aria-labelledby="demo-heading">
          <h2 id="demo-heading">Demo billing</h2>
          <p>{summary.demoNotice}</p>
          <p>
            Demo balance: <strong>{summary.demoBalanceMinor}</strong>
          </p>
          <p>
            This sandbox balance is illustrative only and does not affect real budgets, entitlements
            or enforced limits.
          </p>
        </section>
      ) : null}
      <p className="heimdall-notice" role="status">
        Estimated, reserved, confirmed and uncertain amounts answer different questions and are kept
        separate. Missing cost stays unknown and is never shown as zero.
      </p>
      {page.activeWorkspaceId !== null ? (
        <LimitsPanel workspaceId={page.activeWorkspaceId} />
      ) : null}
      <p className="heimdall-notice" role="note">
        A chart is a view of these tables, not a separate source of truth. Where a chart and the
        table disagree, the table is correct; the figures above are the same figures the server
        enforces against.
      </p>
    </ConsoleShell>
  );
}

interface LimitRow {
  readonly limitId: string;
  readonly kind: string;
  readonly scope: string;
  readonly scopeId: string | null;
  readonly amountMinor: string | null;
  readonly currency: string | null;
  readonly enforced: boolean;
}

/**
 * Real limit editing (FE045). The control reads and writes the same rows the server
 * enforces against; a wider value is refused server-side rather than silently
 * accepted. The demo balance has no effect here, and the panel says so.
 */
async function LimitsPanel({ workspaceId }: { workspaceId: string }) {
  const { getConsoleSession } = await import('@/lib/console-session');
  const session = await getConsoleSession();
  if (!session) return null;
  const listed = await consoleApi<{ limits: readonly LimitRow[] }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/limits`,
    { cookieHeader: session.cookieHeader },
  );
  const limits = listed.ok ? listed.value.limits : [];

  return (
    <section className="heimdall-card" aria-labelledby="limits-heading">
      <h2 id="limits-heading">Enforced limits</h2>
      <p>
        These are the caps the server checks before dispatch. A change here is not a display
        preference: it changes what the gateway will allow.
      </p>
      {!listed.ok ? (
        <p role="alert">Limits could not be loaded: {listed.message}. Reload to try again.</p>
      ) : limits.length === 0 ? (
        <p role="status">No limit rows are configured for this workspace.</p>
      ) : (
        <table tabIndex={0}>
          <caption>Current limits and their enforcement state</caption>
          <thead>
            <tr>
              <th scope="col">Kind</th>
              <th scope="col">Scope</th>
              <th scope="col">Amount (minor)</th>
              <th scope="col">Currency</th>
              <th scope="col">Enforced</th>
              <th scope="col">Change</th>
            </tr>
          </thead>
          <tbody>
            {limits.map((limit) => (
              <tr key={limit.limitId}>
                <td>{limit.kind}</td>
                <td>{limit.scope}</td>
                <td>{limit.amountMinor ?? '—'}</td>
                <td>{limit.currency ?? '—'}</td>
                <td>{limit.enforced ? 'yes' : 'no'}</td>
                <td>
                  <ActionForm
                    action={updateLimitAction}
                    fields={{ workspaceId, limitId: limit.limitId }}
                    submitLabel="Save"
                  >
                    <div className="heimdall-field">
                      <label htmlFor={`amount-${limit.limitId}`}>New amount (minor units)</label>
                      <input
                        id={`amount-${limit.limitId}`}
                        name="amountMinor"
                        inputMode="numeric"
                        pattern="[0-9]*"
                        defaultValue={limit.amountMinor ?? ''}
                      />
                    </div>
                    <div className="heimdall-field">
                      <label htmlFor={`enforced-${limit.limitId}`}>
                        <input
                          id={`enforced-${limit.limitId}`}
                          name="enforced"
                          type="checkbox"
                          defaultChecked={limit.enforced}
                        />{' '}
                        Enforced
                      </label>
                    </div>
                  </ActionForm>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p>
        A wider value than the platform allows is refused by the server with a reason; the form does
        not pre-judge it.
      </p>
    </section>
  );
}
