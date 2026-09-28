import Link from 'next/link';
import { costMinorLabel } from '@/lib/cost-label';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { demoCheckoutAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';
import { DownloadFile } from '@/components/download-file';
import { demoStatement } from '@/lib/demo-statement';

export const metadata = { title: 'Billing', alternates: { canonical: '/console/billing' } };

interface DemoPayment {
  readonly paymentId: string;
  readonly kind: string;
  readonly amountMinor: string;
  readonly currency: string;
  readonly status: string;
  readonly createdAt: string;
  readonly demoOnly: boolean;
}

interface BillingData {
  readonly payments: readonly DemoPayment[];
  readonly demoBalanceMinor: string;
  readonly currency: string;
  readonly notice: string;
}

/**
 * Mock billing (FE046). Every screen carries a persistent "Demo billing — no
 * charge" label; no card/bank field exists and there is no gateway call. The demo
 * balance is sandbox-only and cannot change real caps or entitlements; the screen
 * says so rather than implying a purchasable plan.
 */
export default async function BillingPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<BillingData>(params.workspace, async (ctx) => {
    const history = await consoleApi<BillingData>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/billing/history`,
      { cookieHeader: ctx.cookieHeader },
    );
    return history;
  });
  if (page === null) redirect('/signin?returnTo=/console/billing');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Billing</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Billing</h1>
      <div className="heimdall-notice" role="note">
        <strong>Demo billing — no charge.</strong> These plans, balances and payments are
        illustrative. No payment gateway is used, no card or bank details are ever collected, and a
        demo top-up never changes your real usage limits or inference entitlement.
      </div>
      {page.data ? (
        <>
          <section className="heimdall-card" aria-labelledby="balance-heading">
            <h2 id="balance-heading">Demo balance</h2>
            <p>
              <strong>{costMinorLabel(page.data.demoBalanceMinor, page.data.currency)}</strong>{' '}
              (demo only)
            </p>
          </section>
          <section className="heimdall-card" aria-labelledby="history-heading">
            <h2 id="history-heading">Demo payment history</h2>
            <DownloadFile
              content={demoStatement(page.activeWorkspaceId ?? '', page.data)}
              filename="heimdall-demo-statement.html"
              mimeType="text/html;charset=utf-8"
              label="Download demo statement"
            />
            {page.data.payments.length === 0 ? (
              <p role="status">No demo payments yet.</p>
            ) : (
              <table tabIndex={0}>
                <caption>Simulated payments (no money moved)</caption>
                <thead>
                  <tr>
                    <th scope="col">Payment</th>
                    <th scope="col">Kind</th>
                    <th scope="col">Amount</th>
                    <th scope="col">Status</th>
                    <th scope="col">Created</th>
                    <th scope="col">Demo</th>
                  </tr>
                </thead>
                <tbody>
                  {page.data.payments.map((payment) => (
                    <tr key={payment.paymentId}>
                      <td>
                        <code>{payment.paymentId}</code>
                      </td>
                      <td>{payment.kind}</td>
                      <td>{costMinorLabel(payment.amountMinor, payment.currency)} (demo)</td>
                      <td>{payment.status}</td>
                      <td>{new Date(payment.createdAt).toISOString().slice(0, 10)}</td>
                      <td>{payment.demoOnly ? 'demo' : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
          <p className="heimdall-notice" role="status">
            Checkout simulation (success / decline / pending / cancel / duplicate) runs entirely in
            the sandbox. Real payment processing and commercial pricing remain out of scope.
          </p>
          <section className="heimdall-card" aria-labelledby="demo-checkout">
            <h2 id="demo-checkout">Simulate a checkout</h2>
            <ActionForm
              action={demoCheckoutAction}
              fields={{ workspaceId: page.activeWorkspaceId }}
              submitLabel="Simulate (no charge)"
            >
              <div className="heimdall-field">
                <label htmlFor="checkout-scenario">Scenario</label>
                <select id="checkout-scenario" name="scenario" defaultValue="success">
                  <option value="success">success</option>
                  <option value="declined">declined</option>
                  <option value="pending">pending</option>
                  <option value="cancelled">cancelled</option>
                </select>
              </div>
              <div className="heimdall-field">
                <label htmlFor="checkout-amount">
                  Top-up ({page.data.currency} minor units, demo)
                </label>
                <input
                  id="checkout-amount"
                  name="topUpMinor"
                  inputMode="decimal"
                  pattern="[0-9]+([.][0-9]+)?"
                  defaultValue="500"
                />
              </div>
              <div className="heimdall-field">
                <label htmlFor="checkout-key">Idempotency key</label>
                <input id="checkout-key" name="idempotencyKey" required maxLength={200} />
              </div>
            </ActionForm>
            <p>
              Reusing a key with the same payload replays the original result and credits once. No
              card, bank or other payment detail is collected, and no request leaves this system for
              a payment processor.
            </p>
          </section>
          <p>
            <Link href="/docs">Read the docs</Link> for what the demo ledger does and does not
            affect.
          </p>
        </>
      ) : (
        <section className="heimdall-card">
          <h2>Create a workspace first</h2>
          <p>
            Demo billing is scoped to a workspace. No payment or inference credit is created here.
          </p>
          <Link href="/console">Create a workspace</Link>
        </section>
      )}
    </ConsoleShell>
  );
}
