import { redirect } from 'next/navigation';
import Link from 'next/link';
import { ConsoleShell } from '@/components/console-shell';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Activity', alternates: { canonical: '/console/requests' } };

interface ActivityItem {
  readonly requestId: string;
  readonly status: string;
  readonly selectedCandidateId: string | null;
  readonly actualCandidateId: string | null;
  readonly fallbackUsed: boolean;
  readonly startedAt: string;
  readonly durationMs: number | null;
  readonly selectedToolIds: readonly string[];
}

const TERMINAL_BADGE: Record<string, string> = {
  completed: 'positive',
  rejected: 'caution',
  failed: 'danger',
  cancelled: 'neutral',
  interrupted: 'caution',
  uncertain: 'caution',
  in_progress: 'neutral',
};

/**
 * Request activity (FE044). Requests, not managed tasks: each row is a request
 * with its status, selected vs actual model, fallback flag and duration. An
 * `uncertain` or `interrupted` result is shown distinctly and is never presented
 * as a success.
 */
export default async function RequestsPage({
  searchParams,
}: {
  searchParams: Promise<{
    workspace?: string;
    status?: string;
    cursor?: string;
    applicationId?: string;
  }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<{
    items: readonly ActivityItem[];
    nextCursor: string | null;
  }>(params.workspace, async (ctx) => {
    const query = new URLSearchParams();
    if (params.status) query.set('status', params.status);
    if (params.applicationId) query.set('applicationId', params.applicationId);
    // The endpoint is cursor-paged; a cursor narrows to the next page.
    if (params.cursor) query.set('cursor', params.cursor);
    const list = await consoleApi<{ items: readonly ActivityItem[]; nextCursor?: string | null }>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/activity?${query.toString()}`,
      { cookieHeader: ctx.cookieHeader },
    );
    return list.ok
      ? { ok: true, value: { items: list.value.items, nextCursor: list.value.nextCursor ?? null } }
      : list;
  });
  if (page === null) redirect('/signin?returnTo=/console/requests');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Activity</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const items = page.data?.items ?? [];
  const nextCursor = page.data?.nextCursor ?? null;
  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Activity</h1>
      <p className="heimdall-lede">
        Requests and their routing decisions. This is a diagnostic view, not task management — the
        caller owns conversation history and tool execution.
      </p>
      <form method="get" className="heimdall-inline-form" aria-label="Filter request activity">
        <input type="hidden" name="workspace" value={page.activeWorkspaceId ?? ''} />
        <div className="heimdall-field">
          <label htmlFor="activity-status">Status</label>
          <select id="activity-status" name="status" defaultValue={params.status ?? ''}>
            <option value="">All statuses</option>
            {Object.keys(TERMINAL_BADGE).map((status) => (
              <option key={status} value={status}>
                {status.replaceAll('_', ' ')}
              </option>
            ))}
          </select>
        </div>
        <div className="heimdall-field">
          <label htmlFor="activity-application">Application ID (optional)</label>
          <input
            id="activity-application"
            name="applicationId"
            defaultValue={params.applicationId ?? ''}
          />
        </div>
        <button type="submit">Apply filters</button>
      </form>
      {items.length === 0 ? (
        <section className="heimdall-card">
          <h2>
            {params.status || params.applicationId || params.cursor
              ? 'No requests match this view'
              : 'No requests yet'}
          </h2>
          <p>Issue a key and make a server-side request; it will appear here.</p>
        </section>
      ) : (
        <table tabIndex={0}>
          <caption>Recent requests</caption>
          <thead>
            <tr>
              <th scope="col">Request</th>
              <th scope="col">Status</th>
              <th scope="col">Selected</th>
              <th scope="col">Actual</th>
              <th scope="col">Fallback</th>
              <th scope="col">Tools</th>
              <th scope="col">Duration</th>
              <th scope="col">Started</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.requestId}>
                <td>
                  <Link
                    href={`/console/requests/${encodeURIComponent(item.requestId)}?${new URLSearchParams(
                      {
                        workspace: page.activeWorkspaceId ?? '',
                        ...(params.status ? { status: params.status } : {}),
                        ...(params.applicationId ? { applicationId: params.applicationId } : {}),
                        ...(params.cursor ? { cursor: params.cursor } : {}),
                      },
                    )}`}
                  >
                    <code>{item.requestId}</code>
                  </Link>
                </td>
                <td>
                  <span data-tone={TERMINAL_BADGE[item.status] ?? 'neutral'}>{item.status}</span>
                </td>
                <td>{item.selectedCandidateId ?? '—'}</td>
                <td>{item.actualCandidateId ?? '—'}</td>
                <td>{item.fallbackUsed ? 'yes' : 'no'}</td>
                <td>{item.selectedToolIds.length === 0 ? '—' : item.selectedToolIds.join(', ')}</td>
                <td>{item.durationMs === null ? '—' : `${item.durationMs} ms`}</td>
                <td>{new Date(item.startedAt).toISOString().replace('T', ' ').slice(0, 19)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {nextCursor !== null ? (
        <p>
          <Link
            href={`/console/requests?${new URLSearchParams({
              ...(page.activeWorkspaceId ? { workspace: page.activeWorkspaceId } : {}),
              ...(params.status ? { status: params.status } : {}),
              ...(params.applicationId ? { applicationId: params.applicationId } : {}),
              cursor: nextCursor,
            }).toString()}`}
          >
            Next page →
          </Link>
        </p>
      ) : items.length > 0 ? (
        <p role="status">End of results.</p>
      ) : null}
      <p className="heimdall-notice" role="status">
        Metadata only: prompts and outputs are never shown here by default. An{' '}
        <code>uncertain</code> or <code>interrupted</code> attempt is not a success, and no request
        is retried automatically after content was delivered.
      </p>
    </ConsoleShell>
  );
}
