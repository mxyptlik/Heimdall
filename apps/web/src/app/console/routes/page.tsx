import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { RoutePreviewForm } from '@/components/route-preview-form';
import { RequestSetupStatus } from '@/components/request-setup-status';
import { loadRequestSetup, type RequestSetup } from '@/lib/request-setup';
import { loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Route preview', alternates: { canonical: '/console/routes' } };

/**
 * Route and policy preview (FE041). The preview calls the dry-run `/v1/routes`
 * endpoint, which selects a candidate and tools but never invokes a completion
 * provider. The gateway API key is entered by the operator for this request only;
 * it is forwarded to the gateway and never stored.
 */
export default async function RoutePreviewPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<RequestSetup>(params.workspace, loadRequestSetup);
  if (page === null) redirect('/signin?returnTo=/console/routes');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Route preview</h1>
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
      <h1>Route preview</h1>
      <p className="heimdall-lede">
        Prepare a route without invoking a model: see the selected candidate, the exact tools it
        would expose, the ranked fallbacks, the reasons and the retention decision. This is a dry
        run — no completion provider is called, and no output is generated.
      </p>
      {page.activeWorkspaceId === null ? (
        <section className="heimdall-card">
          <h2>Create a workspace first</h2>
          <p>Routing needs a tenant to scope the policy and catalog snapshot.</p>
          <Link href="/console">Create your workspace</Link>
        </section>
      ) : (
        <>
          <RequestSetupStatus setup={page.data} workspaceId={page.activeWorkspaceId} />
          <RoutePreviewForm setup={page.data} />
          <p className="heimdall-notice" role="status">
            Route preparation can still perform metered semantic classification; it is not always
            free or offline. A refusal (no eligible model, insufficient evidence) is shown as it is
            returned, never as a fabricated selection.
          </p>
          <p>
            <Link
              href={`/console/policies?workspace=${encodeURIComponent(page.activeWorkspaceId ?? '')}`}
            >
              Adjust the policy
            </Link>{' '}
            or{' '}
            <Link
              href={`/console/models?workspace=${encodeURIComponent(page.activeWorkspaceId ?? '')}`}
            >
              check the catalog
            </Link>{' '}
            if a route is refused.
          </p>
        </>
      )}
    </ConsoleShell>
  );
}
