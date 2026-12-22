import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { createSupportTicketAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Support', alternates: { canonical: '/console/support' } };

interface TicketSummary {
  readonly ticketId: string;
  readonly subject: string;
  readonly category: string;
  readonly status: string;
  readonly priority: string;
  readonly unread: boolean;
  readonly createdAt: string;
  readonly updatedAt: string;
}

/**
 * Customer support (FE066). Lists the tickets this account may see and raises a
 * new one. The server decides visibility: a developer sees only their own
 * tickets, an owner or admin sees the workspace's. Internal notes are never in
 * this response, so this page cannot leak one even by accident.
 */
export default async function SupportPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<{ tickets: readonly TicketSummary[]; total: number }>(
    params.workspace,
    async (ctx) => {
      const list = await consoleApi<{ tickets: readonly TicketSummary[]; total: number }>(
        `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/support/tickets`,
        { cookieHeader: ctx.cookieHeader },
      );
      return list.ok ? { ok: true, value: list.value } : list;
    },
  );
  if (page === null) redirect('/signin?returnTo=/console/support');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Support</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.status === 403
            ? 'Your role cannot view support tickets in this workspace.'
            : page.error.message}
        </div>
      </ConsoleShell>
    );
  }

  const tickets = page.data?.tickets ?? [];

  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Support</h1>
      <p className="heimdall-lede">
        Send a question or report a problem. Replies appear in your ticket when the support team
        responds. Never paste an API key, provider key or another secret into a ticket — attach the
        request id instead.
      </p>

      <section className="heimdall-card" aria-labelledby="your-tickets">
        <h2 id="your-tickets">Your tickets</h2>
        {tickets.length === 0 ? (
          <p role="status">No tickets yet.</p>
        ) : (
          <table tabIndex={0}>
            <caption>Tickets visible to you</caption>
            <thead>
              <tr>
                <th scope="col">Subject</th>
                <th scope="col">Category</th>
                <th scope="col">Status</th>
                <th scope="col">Priority</th>
                <th scope="col">Updated</th>
              </tr>
            </thead>
            <tbody>
              {tickets.map((ticket) => (
                <tr key={ticket.ticketId}>
                  <td>
                    <Link
                      href={`/console/support/${encodeURIComponent(ticket.ticketId)}?workspace=${encodeURIComponent(page.activeWorkspaceId ?? '')}`}
                    >
                      {ticket.subject}
                      {ticket.unread ? ' · new reply' : ''}
                    </Link>
                  </td>
                  <td>{ticket.category}</td>
                  <td>{ticket.status}</td>
                  <td>{ticket.priority}</td>
                  <td>{new Date(ticket.updatedAt).toISOString().slice(0, 16).replace('T', ' ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {page.activeWorkspaceId === null ? (
        <p className="heimdall-notice" role="status">
          Create a workspace before raising a ticket.
        </p>
      ) : (
        <section className="heimdall-card" aria-labelledby="new-ticket">
          <h2 id="new-ticket">Raise a ticket</h2>
          <ActionForm
            action={createSupportTicketAction}
            fields={{ workspaceId: page.activeWorkspaceId }}
            submitLabel="Submit ticket"
          >
            <div className="heimdall-field">
              <label htmlFor="ticket-subject">Subject</label>
              <input id="ticket-subject" name="subject" required maxLength={200} />
            </div>
            <div className="heimdall-field">
              <label htmlFor="ticket-category">Category</label>
              <select id="ticket-category" name="category" defaultValue="account">
                <option value="account">Account and sign-in</option>
                <option value="billing">Billing</option>
                <option value="inference">Inference and routing</option>
                <option value="connection">Provider connection</option>
                <option value="security">Security</option>
                <option value="other">Other</option>
              </select>
            </div>
            <div className="heimdall-field">
              <label htmlFor="ticket-description">Description</label>
              <textarea id="ticket-description" name="description" required rows={6} />
            </div>
            <div className="heimdall-field">
              <label htmlFor="ticket-application">Application id (optional)</label>
              <input id="ticket-application" name="applicationId" maxLength={200} />
            </div>
            <div className="heimdall-field">
              <label htmlFor="ticket-request">Request id (optional)</label>
              <input id="ticket-request" name="requestId" maxLength={200} />
            </div>
          </ActionForm>
          <p>
            An application or request id is checked against this workspace; a reference from another
            workspace is rejected rather than stored.
          </p>
        </section>
      )}
    </ConsoleShell>
  );
}
