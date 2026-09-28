import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import {
  requestDeletionAction,
  requestExportAction,
  revokeSessionAction,
  setRetentionAction,
  updateProfileAction,
} from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';
import { getConsoleSession } from '@/lib/console-session';

export const metadata = { title: 'Settings', alternates: { canonical: '/console/settings' } };

interface AccountProfile {
  fullName: string;
  email: string;
  company: string | null;
  role: string | null;
  intendedUse: string | null;
  bio: string | null;
}

interface Session {
  readonly sessionId: string;
  readonly createdAt: string;
  readonly expiresAt: string;
  readonly lastSeenAt: string;
  readonly userAgent: string | null;
}

interface AuditEvent {
  readonly eventId: string;
  readonly action: string;
  readonly resourceType: string;
  readonly resourceId: string | null;
  readonly actorAccountId: string | null;
  readonly createdAt: string;
}

interface DataJob {
  readonly jobId: string;
  readonly kind: 'export' | 'deletion';
  readonly status: string;
  readonly error: string | null;
  readonly createdAt: string;
  readonly finishedAt: string | null;
}

interface Closure {
  readonly closureId: string;
  readonly status: string;
  readonly createdAt: string;
}

/**
 * Account, security, retention and privacy settings (FE050). Every control here
 * is backed by a real gateway operation: the profile PATCH, the session list and
 * revoke, the retention write, and the export/deletion jobs. Nothing shows a
 * success state the server did not actually produce, and deletion is refused
 * until the owner re-authenticates.
 */
export default async function SettingsPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const session = await getConsoleSession();
  if (!session) redirect('/signin?returnTo=/console/settings');
  const params = await searchParams;

  const sessionsResponse = await consoleApi<{
    sessions: readonly Session[];
    currentSessionId: string;
  }>('/console/v1/sessions', { cookieHeader: session.cookieHeader });
  const profileResponse = await consoleApi<AccountProfile>('/console/v1/profile', {
    cookieHeader: session.cookieHeader,
  });
  const sessions = sessionsResponse.ok ? sessionsResponse.value.sessions : [];
  const currentSessionId = sessionsResponse.ok ? sessionsResponse.value.currentSessionId : '';

  const page = await loadConsolePage<{
    audit: readonly AuditEvent[];
    retention: { activityDays: number; auditDays: number } | null;
    errors: { audit: string | null; retention: string | null; jobs: string | null };
    jobs: readonly DataJob[];
    closure: Closure | null;
    workspaceName: string;
  }>(params.workspace ?? undefined, async (ctx) => {
    const workspaceName =
      session.context.workspaces.find((w) => w.workspaceId === ctx.workspaceId)?.name ??
      ctx.workspaceId;
    const [audit, retention, jobs] = await Promise.all([
      consoleApi<{ items: readonly AuditEvent[] }>(
        `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/audit?limit=25`,
        { cookieHeader: ctx.cookieHeader },
      ),
      consoleApi<{ effective: { activityDays: number; auditDays: number } }>(
        `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/retention`,
        { cookieHeader: ctx.cookieHeader },
      ),
      consoleApi<{ jobs: readonly DataJob[]; closure: Closure | null }>(
        `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/data/jobs`,
        { cookieHeader: ctx.cookieHeader },
      ),
    ]);
    return {
      ok: true as const,
      value: {
        audit: audit.ok ? audit.value.items : [],
        retention: retention.ok ? retention.value.effective : null,
        errors: {
          audit: audit.ok ? null : audit.message,
          retention: retention.ok ? null : retention.message,
          jobs: jobs.ok ? null : jobs.message,
        },
        jobs: jobs.ok ? jobs.value.jobs : [],
        closure: jobs.ok ? jobs.value.closure : null,
        workspaceName,
      },
    };
  });

  if (page === null) redirect('/signin?returnTo=/console/settings');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Settings</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.status === 403 ? 'Your role cannot view these settings.' : page.error.message}
        </div>
      </ConsoleShell>
    );
  }

  const profile = profileResponse.ok ? profileResponse.value : null;
  const data = page.data;
  const isAdmin =
    page.activeWorkspaceId !== null &&
    ['owner', 'admin'].includes(
      page.workspaces.find((w) => w.workspaceId === page.activeWorkspaceId)?.role ?? '',
    );

  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Settings</h1>

      <section className="heimdall-card" aria-labelledby="diagnostics">
        <h2 id="diagnostics">Diagnostics</h2>
        <p>
          A redacted bundle is generated in your session for support purposes. It is never uploaded
          automatically; it excludes secrets, session tokens, provider credentials and prompt
          content, and it names what it excludes. Review it before sharing.
        </p>
        <p>
          <a
            className="heimdall-button heimdall-button--secondary"
            href={`/api/diagnostics${page.activeWorkspaceId ? `?workspace=${encodeURIComponent(page.activeWorkspaceId)}` : ''}`}
          >
            Download diagnostic bundle
          </a>
        </p>
      </section>

      <section className="heimdall-card" aria-labelledby="profile">
        <h2 id="profile">Profile</h2>
        <p>
          Edit the profile associated with your Heimdall account. For an email/password account,
          password recovery starts from the sign-in page. For Google, manage your Google credentials
          with Google.
        </p>
        {profile ? (
          <ActionForm action={updateProfileAction} fields={{}} submitLabel="Save profile">
            <div className="heimdall-field">
              <label htmlFor="set-name">Full name</label>
              <input id="set-name" name="fullName" defaultValue={profile.fullName} required />
            </div>
            <div className="heimdall-field">
              <label htmlFor="set-company">Company / team (optional)</label>
              <input id="set-company" name="company" defaultValue={profile.company ?? ''} />
            </div>
            <div className="heimdall-field">
              <label htmlFor="set-role">Role (optional)</label>
              <input id="set-role" name="role" defaultValue={profile.role ?? ''} />
            </div>
            <div className="heimdall-field">
              <label htmlFor="set-use">Intended use (optional)</label>
              <select id="set-use" name="intendedUse" defaultValue={profile.intendedUse ?? ''}>
                <option value="">Not specified</option>
                {profile.intendedUse &&
                !['coding', 'chat', 'rag', 'other'].includes(profile.intendedUse) ? (
                  <option value={profile.intendedUse}>{profile.intendedUse}</option>
                ) : null}
                <option value="coding">Coding</option>
                <option value="chat">Chat</option>
                <option value="rag">RAG</option>
                <option value="other">Other</option>
              </select>
            </div>
            <div className="heimdall-field">
              <label htmlFor="set-bio">Short bio (optional)</label>
              <textarea
                id="set-bio"
                name="bio"
                rows={3}
                maxLength={1000}
                defaultValue={profile.bio ?? ''}
              />
            </div>
          </ActionForm>
        ) : (
          <p role="alert">
            Your profile could not be loaded. Reload before editing to avoid overwriting existing
            details.
          </p>
        )}
      </section>

      <section className="heimdall-card" aria-labelledby="sessions">
        <h2 id="sessions">Sessions</h2>
        <p>
          Each row is a signed-in browser. Revoking one takes effect immediately for that browser;
          the current session is marked so you do not lock yourself out by accident.
        </p>
        {!sessionsResponse.ok ? (
          <p role="alert">
            Sessions could not be loaded: {sessionsResponse.message}. Reload to try again.
          </p>
        ) : sessions.length === 0 ? (
          <p role="status">No active sessions reported.</p>
        ) : (
          <table tabIndex={0}>
            <caption>Active sessions</caption>
            <thead>
              <tr>
                <th scope="col">Last seen</th>
                <th scope="col">Expires</th>
                <th scope="col">Client</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((row) => (
                <tr key={row.sessionId}>
                  <td>{new Date(row.lastSeenAt).toISOString().slice(0, 16).replace('T', ' ')}</td>
                  <td>{new Date(row.expiresAt).toISOString().slice(0, 16).replace('T', ' ')}</td>
                  <td>{row.userAgent ?? 'unknown client'}</td>
                  <td>
                    {row.sessionId === currentSessionId ? (
                      'this session'
                    ) : (
                      <ActionForm
                        action={revokeSessionAction}
                        fields={{ sessionId: row.sessionId }}
                        submitLabel="Revoke"
                      />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {page.activeWorkspaceId !== null ? (
        <section className="heimdall-card" aria-labelledby="retention">
          <h2 id="retention">Retention</h2>
          <p>
            These windows bound what activity and audit reads return. They are enforced by the
            storage layer, not by hiding rows in the interface.
          </p>
          {data?.retention ? (
            isAdmin ? (
              <ActionForm
                action={setRetentionAction}
                fields={{ workspaceId: page.activeWorkspaceId }}
                submitLabel="Save retention"
              >
                <div className="heimdall-field">
                  <label htmlFor="ret-activity">Activity retention (days, 1–3650)</label>
                  <input
                    id="ret-activity"
                    name="activityDays"
                    type="number"
                    min={1}
                    max={3650}
                    defaultValue={data.retention.activityDays}
                    required
                  />
                </div>
                <div className="heimdall-field">
                  <label htmlFor="ret-audit">Audit retention (days, 1–3650)</label>
                  <input
                    id="ret-audit"
                    name="auditDays"
                    type="number"
                    min={1}
                    max={3650}
                    defaultValue={data.retention.auditDays}
                    required
                  />
                </div>
              </ActionForm>
            ) : (
              <p className="heimdall-notice" role="status">
                Activity: {data.retention.activityDays} days. Audit: {data.retention.auditDays}{' '}
                days. Only an owner or admin can change these windows in {data.workspaceName}.
              </p>
            )
          ) : (
            <p role="alert">
              Retention could not be loaded: {data?.errors.retention ?? 'unknown state'}. Reload
              before changing these settings.
            </p>
          )}
        </section>
      ) : null}

      {isAdmin ? (
        <>
          <section className="heimdall-card" aria-labelledby="data-jobs">
            <h2 id="data-jobs">Export and deletion</h2>
            <p>
              An export produces a redacted bundle: secrets, session tokens, provider credentials
              and prompt content are excluded and named as excluded. A deletion removes workspace
              data for real and requires a fresh re-authentication.
            </p>
            {page.activeWorkspaceId !== null ? (
              <ActionForm
                action={requestExportAction}
                fields={{ workspaceId: page.activeWorkspaceId }}
                submitLabel="Request export"
              />
            ) : null}
            {data?.errors.jobs ? (
              <p role="alert">
                Data-control jobs could not be loaded: {data.errors.jobs}. Reload to try again.
              </p>
            ) : data && data.jobs.length > 0 ? (
              <table tabIndex={0}>
                <caption>Data-control jobs</caption>
                <thead>
                  <tr>
                    <th scope="col">Kind</th>
                    <th scope="col">Status</th>
                    <th scope="col">Created</th>
                    <th scope="col">Error</th>
                  </tr>
                </thead>
                <tbody>
                  {data.jobs.map((job) => (
                    <tr key={job.jobId}>
                      <td>{job.kind}</td>
                      <td>{job.status}</td>
                      <td>
                        {new Date(job.createdAt).toISOString().slice(0, 16).replace('T', ' ')}
                      </td>
                      <td>{job.error ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p role="status">No data-control jobs have run.</p>
            )}
          </section>

          <section className="heimdall-card" aria-labelledby="danger">
            <h2 id="danger">Delete this workspace</h2>
            {data?.errors.jobs ? (
              <p role="alert">
                Workspace closure state could not be loaded. Reload before requesting deletion.
              </p>
            ) : data?.closure && data.closure.status === 'completed' ? (
              <p className="heimdall-notice" role="status">
                This workspace was closed by a completed deletion request.
              </p>
            ) : (
              <>
                <p>
                  Deletion removes this workspace&apos;s applications, memberships, tickets and
                  limits. It cannot be undone. The owner role and a recent sign-in are both
                  required, so this will be refused with a clear reason if either is missing.
                </p>
                {page.activeWorkspaceId !== null ? (
                  <ActionForm
                    action={requestDeletionAction}
                    fields={{
                      workspaceId: page.activeWorkspaceId,
                      confirmName: data?.workspaceName ?? '',
                    }}
                    submitLabel="Delete workspace"
                  >
                    <div className="heimdall-field">
                      <label htmlFor="del-reason">Reason (optional)</label>
                      <input id="del-reason" name="reason" maxLength={500} />
                    </div>
                    <div className="heimdall-field">
                      <label htmlFor="del-confirm">
                        Type the workspace name exactly: <strong>{data?.workspaceName}</strong>
                      </label>
                      <input id="del-confirm" name="confirm" required autoComplete="off" />
                    </div>
                  </ActionForm>
                ) : null}
              </>
            )}
          </section>
        </>
      ) : null}

      {isAdmin ? (
        <section className="heimdall-card" aria-labelledby="audit">
          <h2 id="audit">Audit</h2>
          <p>
            Security-relevant changes in this workspace. Secrets, tokens and prompt content are
            never recorded here.
          </p>
          {data?.errors.audit ? (
            <p role="alert">
              Audit events could not be loaded: {data.errors.audit}. Reload to try again.
            </p>
          ) : data && data.audit.length > 0 ? (
            <table tabIndex={0}>
              <caption>Recent audit events</caption>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Action</th>
                  <th scope="col">Resource</th>
                </tr>
              </thead>
              <tbody>
                {data.audit.map((event) => (
                  <tr key={event.eventId}>
                    <td>
                      {new Date(event.createdAt).toISOString().slice(0, 16).replace('T', ' ')}
                    </td>
                    <td>{event.action}</td>
                    <td>
                      {event.resourceType}
                      {event.resourceId ? ` · ${event.resourceId}` : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p role="status">No audit events recorded yet.</p>
          )}
        </section>
      ) : null}
    </ConsoleShell>
  );
}
