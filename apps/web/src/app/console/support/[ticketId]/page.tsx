import { redirect } from 'next/navigation';
import Link from 'next/link';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { replySupportTicketAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Ticket', alternates: { canonical: '/console/support' } };

interface TicketDetail {
  readonly ticketId: string;
  readonly subject: string;
  readonly category: string;
  readonly status: string;
  readonly priority: string;
  readonly applicationId: string | null;
  readonly requestId: string | null;
  readonly createdAt: string;
  readonly updatedAt: string;
  readonly messages: readonly {
    readonly messageId: string;
    readonly authorKind: string;
    readonly body: string;
    readonly createdAt: string;
  }[];
  readonly events: readonly {
    readonly kind: string;
    readonly fromValue: string | null;
    readonly toValue: string | null;
    readonly createdAt: string;
  }[];
}

/**
 * One customer ticket (FE066). The gateway returns public messages only; an
 * internal operator note cannot appear in this payload, which is why the page
 * can render every message without a visibility filter of its own.
 */
export default async function TicketPage({
  params,
  searchParams,
}: {
  params: Promise<{ ticketId: string }>;
  searchParams: Promise<{ workspace?: string }>;
}) {
  const { ticketId } = await params;
  const query = await searchParams;
  const page = await loadConsolePage<TicketDetail>(query.workspace, async (ctx) => {
    const detail = await consoleApi<TicketDetail>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/support/tickets/${encodeURIComponent(ticketId)}`,
      { cookieHeader: ctx.cookieHeader },
    );
    return detail.ok ? { ok: true, value: detail.value } : detail;
  });
  if (page === null) redirect('/signin?returnTo=/console/support');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Ticket</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.status === 404
            ? 'This ticket does not exist, or it is not visible to your account.'
            : page.error.message}
        </div>
      </ConsoleShell>
    );
  }

  const ticket = page.data;
  if (!ticket) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Ticket</h1>
        <p role="status">No ticket loaded.</p>
      </ConsoleShell>
    );
  }

  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>{ticket.subject}</h1>
      <p>
        <Link
          href={`/console/support?workspace=${encodeURIComponent(page.activeWorkspaceId ?? '')}`}
        >
          ← Your support tickets
        </Link>
      </p>
      <p className="heimdall-lede">
        {ticket.category} · {ticket.status} · {ticket.priority}
      </p>

      <section className="heimdall-card" aria-labelledby="conversation">
        <h2 id="conversation">Conversation</h2>
        <ol className="heimdall-thread">
          {ticket.messages.map((message) => (
            <li key={message.messageId}>
              <p className="heimdall-thread-meta">
                {message.authorKind === 'customer' ? 'You' : 'Heimdall support'} ·{' '}
                {new Date(message.createdAt).toISOString().slice(0, 16).replace('T', ' ')}
              </p>
              <p>{message.body}</p>
            </li>
          ))}
        </ol>
        {ticket.status === 'closed' ? (
          <p className="heimdall-notice" role="status">
            This ticket is closed. Open a new ticket if the problem returns.
          </p>
        ) : (
          <ActionForm
            action={replySupportTicketAction}
            fields={{ workspaceId: page.activeWorkspaceId, ticketId: ticket.ticketId }}
            submitLabel="Send reply"
          >
            <div className="heimdall-field">
              <label htmlFor="reply-body">Reply</label>
              <textarea id="reply-body" name="body" required rows={5} />
            </div>
          </ActionForm>
        )}
      </section>

      <section className="heimdall-card" aria-labelledby="history">
        <h2 id="history">History</h2>
        {ticket.events.length === 0 ? <p role="status">No history yet.</p> : null}
        <ul>
          {ticket.events.map((event, index) => (
            <li key={`${event.kind}-${index}`}>
              {event.kind}
              {event.fromValue && event.toValue
                ? `: ${event.fromValue} → ${event.toValue}`
                : ''} · {new Date(event.createdAt).toISOString().slice(0, 16).replace('T', ' ')}
            </li>
          ))}
        </ul>
      </section>
    </ConsoleShell>
  );
}
