import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { archiveApplicationAction, createApplicationAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = {
  title: 'Applications',
  alternates: { canonical: '/console/applications' },
};

interface Application {
  readonly applicationId: string;
  readonly name: string;
  readonly profile: string;
  readonly environment: string;
  readonly policyVersion: string | null;
  readonly status: string;
  readonly revision: number;
  readonly updatedAt: string;
}

const PROFILE_HELP: Record<string, string> = {
  'coding-agent': 'Coding-agent workloads retain the selected model across a continuing task.',
  chat: 'Chat generally selects per invocation.',
  rag: 'RAG selects per invocation. Your application owns retrieval; tool selection is optional.',
};

/**
 * Applications list (FE038). Real data from the gateway; environment labels are
 * shown as labels, not as an enforced isolation claim, exactly as the backend
 * defines them.
 */
export default async function ApplicationsPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<readonly Application[]>(params.workspace, async (ctx) => {
    const list = await consoleApi<{ applications: readonly Application[] }>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/applications`,
      { cookieHeader: ctx.cookieHeader },
    );
    return list.ok ? { ok: true, value: list.value.applications } : list;
  });
  if (page === null) redirect('/signin?returnTo=/console/applications');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Applications</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const applications = page.data ?? [];
  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Applications</h1>
      {page.activeWorkspaceId === null ? (
        <section className="heimdall-card">
          <h2>Start with a workspace</h2>
          <p>A workspace holds your applications, policies, provider connections and team.</p>
          <Link className="heimdall-button" href="/console">
            Create a workspace
          </Link>
        </section>
      ) : (
        <>
          {applications.length === 0 ? (
            <section className="heimdall-card">
              <h2>No applications yet</h2>
              <p>
                An application binds a workload profile, an environment label and a policy version,
                and holds its own keys. Create one to continue.
              </p>
            </section>
          ) : null}
          <section className="heimdall-card" aria-labelledby="create-application">
            <h2 id="create-application">Create an application</h2>
            <ActionForm
              action={createApplicationAction}
              fields={{ workspaceId: page.activeWorkspaceId }}
              submitLabel="Create"
            >
              <div className="heimdall-field">
                <label htmlFor="app-name">Name</label>
                <input id="app-name" name="name" required maxLength={200} />
              </div>
              <div className="heimdall-field">
                <label htmlFor="app-profile">Profile</label>
                <select id="app-profile" name="profile" defaultValue="coding-agent">
                  <option value="coding-agent">coding-agent</option>
                  <option value="chat">chat</option>
                  <option value="rag">rag</option>
                </select>
              </div>
              <div className="heimdall-field">
                <label htmlFor="app-environment">Environment (label)</label>
                <select id="app-environment" name="environment" defaultValue="development">
                  <option value="development">development</option>
                  <option value="staging">staging</option>
                  <option value="production">production</option>
                </select>
              </div>
            </ActionForm>
          </section>
          {applications.length > 0 ? (
            <ul className="heimdall-card-list">
              {applications.map((application) => (
                <li key={application.applicationId} className="heimdall-card">
                  <h2>
                    {application.name}{' '}
                    {application.status === 'archived' ? (
                      <span className="heimdall-console-role">archived</span>
                    ) : null}
                  </h2>
                  <p>{PROFILE_HELP[application.profile] ?? application.profile}</p>
                  <dl>
                    <dt>Profile</dt>
                    <dd>{application.profile}</dd>
                    <dt>Environment</dt>
                    <dd>{application.environment} (label, not an isolation boundary)</dd>
                    <dt>Policy version</dt>
                    <dd>{application.policyVersion ?? 'inherit latest'}</dd>
                    <dt>Revision</dt>
                    <dd>{application.revision}</dd>
                  </dl>
                  <Link
                    href={`/console/keys?workspace=${encodeURIComponent(page.activeWorkspaceId ?? '')}&application=${encodeURIComponent(application.applicationId)}`}
                  >
                    Manage keys
                  </Link>
                  {application.status === 'active' ? (
                    <ActionForm
                      action={archiveApplicationAction}
                      fields={{
                        workspaceId: page.activeWorkspaceId,
                        applicationId: application.applicationId,
                        expectedRevision: application.revision,
                      }}
                      submitLabel="Archive"
                      confirmation="Archiving stops this application from serving new work. Its existing activity remains available. Confirm that your integration no longer needs it."
                    />
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}
        </>
      )}
    </ConsoleShell>
  );
}
