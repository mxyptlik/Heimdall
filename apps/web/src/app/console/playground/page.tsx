import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { PlaygroundComposer } from '@/components/playground-stream';
import { RequestSetupStatus } from '@/components/request-setup-status';
import { loadRequestSetup, type RequestSetup } from '@/lib/request-setup';
import { loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Playground', alternates: { canonical: '/console/playground' } };

/**
 * Controlled invocation playground (FE047). This is a **live** call under real
 * budgets, distinct from the dry-run route preview. It reports interruption and
 * uncertain cost honestly, never retries a committed answer, and the gateway key
 * is used for this request only.
 */
export default async function PlaygroundPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<RequestSetup>(params.workspace, loadRequestSetup);
  if (page === null) redirect('/signin?returnTo=/console/playground');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Playground</h1>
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
      <h1>Playground</h1>
      <div className="heimdall-notice" role="note">
        <strong>Live mode.</strong> This invocation calls a real provider under your policy and real
        budget. It may incur a charge. Nothing runs until you submit, and no second invocation is
        started automatically. Eligible pre-content provider fallback follows your policy.
      </div>
      {page.activeWorkspaceId === null ? (
        <section className="heimdall-card">
          <h2>Create a workspace first</h2>
          <p>A live invocation needs a tenant, a published policy and a configured provider.</p>
          <Link className="heimdall-button" href="/console/applications">
            Set up an application
          </Link>
        </section>
      ) : (
        <>
          <RequestSetupStatus setup={page.data} workspaceId={page.activeWorkspaceId} />
          <PlaygroundComposer setup={page.data} />
          <p className="heimdall-notice" role="status">
            If the result is <strong>interrupted</strong>, the delivered text is preserved and never
            spliced onto a second model. If the outcome is uncertain, no retry is offered
            automatically — the attempt may have been charged.
          </p>
          <p>
            Prefer a dry run first? Use the{' '}
            <Link
              href={`/console/routes?workspace=${encodeURIComponent(page.activeWorkspaceId ?? '')}`}
            >
              route preview
            </Link>
            ; it selects a candidate without invoking a provider.
          </p>
        </>
      )}
    </ConsoleShell>
  );
}
