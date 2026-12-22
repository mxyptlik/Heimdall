import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { createKeyAction, revokeKeyAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'API keys', alternates: { canonical: '/console/keys' } };

interface Application {
  readonly applicationId: string;
  readonly name: string;
  readonly profile: string;
}
interface KeyRow {
  readonly keyId: string;
  readonly prefix: string;
  readonly name: string;
  readonly status: string;
  readonly createdAt: string;
  readonly expiresAt: string | null;
  readonly lastUsedAt: string | null;
}

/**
 * API-key management (FE037). Keys are application-scoped: the screen first
 * selects an application, then lists its keys. Secrets are never listed — the
 * one-time reveal belongs to the create flow, and this page states that plainly.
 */
export default async function KeysPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string; application?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<{ applications: readonly Application[] } | null>(
    params.workspace,
    async (ctx) => {
      const apps = await consoleApi<{ applications: readonly Application[] }>(
        `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/applications`,
        { cookieHeader: ctx.cookieHeader },
      );
      if (!apps.ok) return apps;
      return { ok: true, value: { applications: apps.value.applications } };
    },
  );
  if (page === null) redirect('/signin?returnTo=/console/keys');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>API keys</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const applications = page.data?.applications ?? [];
  const canManageKeys = ['owner', 'admin', 'developer'].includes(
    page.workspaces.find((workspace) => workspace.workspaceId === page.activeWorkspaceId)?.role ??
      '',
  );
  const selectedApplicationId =
    params.application && applications.some((a) => a.applicationId === params.application)
      ? params.application
      : applications[0]?.applicationId;

  let keys: readonly KeyRow[] = [];
  let keysError: string | null = null;
  if (selectedApplicationId) {
    const session = await loadConsolePage<readonly KeyRow[]>(params.workspace, async (ctx) => {
      const list = await consoleApi<{ keys: readonly KeyRow[] }>(
        `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/applications/${encodeURIComponent(selectedApplicationId)}/keys`,
        { cookieHeader: ctx.cookieHeader },
      );
      return list.ok ? { ok: true, value: list.value.keys } : list;
    });
    if (session && !('error' in session) && session.data) keys = session.data;
    else
      keysError =
        session && 'error' in session
          ? session.error.message
          : 'Your session expired. Sign in again.';
  }

  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>API keys</h1>
      {keysError ? (
        <p role="alert">
          API keys could not be loaded: {keysError}. Reload this page to try again.
        </p>
      ) : null}
      {applications.length === 0 ? (
        <section className="heimdall-card">
          <h2>Create an application first</h2>
          <p>Keys are scoped to an application. Create one to bind a policy and hold its keys.</p>
          <Link
            className="heimdall-button"
            href={
              page.activeWorkspaceId === null
                ? '/console'
                : `/console/applications?workspace=${encodeURIComponent(page.activeWorkspaceId)}`
            }
          >
            Go to applications
          </Link>
        </section>
      ) : (
        <>
          <form method="get" className="heimdall-inline-form">
            <input type="hidden" name="workspace" value={page.activeWorkspaceId ?? ''} />
            <label htmlFor="application">Application</label>
            <select id="application" name="application" defaultValue={selectedApplicationId}>
              {applications.map((application) => (
                <option key={application.applicationId} value={application.applicationId}>
                  {application.name} ({application.profile})
                </option>
              ))}
            </select>
            <button type="submit">Show keys</button>
          </form>
          {keysError ? null : keys.length === 0 ? (
            <p role="status">No keys yet for this application.</p>
          ) : (
            <table tabIndex={0}>
              <caption>Keys for the selected application</caption>
              <thead>
                <tr>
                  <th scope="col">Prefix</th>
                  <th scope="col">Name</th>
                  <th scope="col">Status</th>
                  <th scope="col">Created</th>
                  <th scope="col">Expires</th>
                  <th scope="col">Last used</th>
                </tr>
              </thead>
              <tbody>
                {keys.map((key) => (
                  <tr key={key.keyId}>
                    <td>
                      <code>{key.prefix}…</code>
                    </td>
                    <td>{key.name}</td>
                    <td>{key.status}</td>
                    <td>{new Date(key.createdAt).toISOString().slice(0, 10)}</td>
                    <td>
                      {key.expiresAt ? new Date(key.expiresAt).toISOString().slice(0, 10) : '—'}
                    </td>
                    <td>
                      {key.lastUsedAt ? new Date(key.lastUsedAt).toISOString().slice(0, 10) : '—'}
                    </td>
                    <td>
                      {key.status === 'active' && canManageKeys ? (
                        <ActionForm
                          action={revokeKeyAction}
                          fields={{
                            workspaceId: page.activeWorkspaceId,
                            applicationId: selectedApplicationId,
                            keyId: key.keyId,
                          }}
                          submitLabel="Revoke"
                          confirmation="Revoking this key immediately denies later requests using it. Existing output is not undone. Confirm only if your application is ready to stop using this key."
                        />
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {canManageKeys ? (
            <section className="heimdall-card" aria-labelledby="create-key-heading">
              <h2 id="create-key-heading">Create a key</h2>
              <ActionForm
                action={createKeyAction}
                fields={{
                  workspaceId: page.activeWorkspaceId,
                  applicationId: selectedApplicationId,
                }}
                submitLabel="Create key"
                secretLabel="New API key:"
              >
                <div className="heimdall-field">
                  <label htmlFor="key-name">Name</label>
                  <input id="key-name" name="name" required maxLength={200} />
                </div>
                <div className="heimdall-field">
                  <label htmlFor="key-expires">Expires (optional)</label>
                  <input id="key-expires" name="expiresAt" type="date" />
                </div>
              </ActionForm>
            </section>
          ) : (
            <p role="note">
              Your workspace role cannot manage API keys. Ask a workspace owner or administrator for
              access.
            </p>
          )}
          <div className="heimdall-notice" role="status">
            Full keys are shown once when created and can never be listed again. Only a safe prefix
            is displayed. Revoking a key takes effect immediately: later requests with it are
            denied.
          </div>
        </>
      )}
    </ConsoleShell>
  );
}
