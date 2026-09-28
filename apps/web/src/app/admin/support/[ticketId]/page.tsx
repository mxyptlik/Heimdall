import { getOperatorSession, operatorApi } from '@/lib/operator-session';
import { ActionForm } from '@/components/action-form';
import {
  assignTicketAction,
  replyTicketAction,
  setTicketStatusAction,
} from '@/lib/operator-actions';

export const metadata = { title: 'Ticket', robots: { index: false, follow: false } };

interface OperatorTicketDetail {
  readonly ticketId: string;
  readonly workspaceId: string;
  readonly createdByAccountId: string;
  readonly subject: string;
  readonly category: string;
  readonly status: string;
  readonly priority: string;
  readonly assigneeAccountId: string | null;
  readonly createdAt: string;
  readonly updatedAt: string;
  readonly messages: readonly {
    readonly messageId: string;
    readonly authorKind: string;
    readonly visibility: string;
    readonly body: string;
    readonly createdAt: string;
  }[];
  readonly events: readonly {
    readonly kind: string;
    readonly actorAccountId: string | null;
    readonly fromValue: string | null;
    readonly toValue: string | null;
    readonly createdAt: string;
  }[];
}

const TRANSITIONS: readonly string[] = [
  'open',
  'in_progress',
  'waiting_on_customer',
  'resolved',
  'closed',
];

/**
 * One operator ticket (FE067): conversation with internal notes marked, plus
 * assignment, status and reply. The status control offers every state; the
 * gateway rejects a transition its table does not allow, so the form is a
 * convenience rather than the rule.
 */
export default async function AdminTicketPage({
  params,
}: {
  params: Promise<{ ticketId: string }>;
}) {
  const { ticketId } = await params;
  const session = await getOperatorSession();
  if (!session) return null;

  const loaded = await operatorApi<OperatorTicketDetail>(
    `/console/v1/operator/support/tickets/${encodeURIComponent(ticketId)}`,
    { session },
  );
  if (!loaded.ok) {
    return (
      <>
        <h1>Ticket</h1>
        <div className="heimdall-notice" role="alert">
          {loaded.status === 404 ? 'Ticket not found.' : loaded.message}
        </div>
      </>
    );
  }
  const ticket = loaded.value;

  return (
    <>
      <h1>{ticket.subject}</h1>
      <p className="heimdall-lede">
        Workspace {ticket.workspaceId} · {ticket.category} · {ticket.status} · {ticket.priority}
      </p>

      <section className="heimdall-card" aria-labelledby="conversation">
        <h2 id="conversation">Conversation</h2>
        <ol className="heimdall-thread">
          {ticket.messages.map((message) => (
            <li key={message.messageId}>
              <p className="heimdall-thread-meta">
                {message.authorKind === 'operator' ? 'Operator' : 'Customer'}
                {message.visibility === 'internal'
                  ? ' · INTERNAL NOTE (not sent)'
                  : ' · public'} ·{' '}
                {new Date(message.createdAt).toISOString().slice(0, 16).replace('T', ' ')}
              </p>
              <p>{message.body}</p>
            </li>
          ))}
        </ol>
        <ActionForm
          action={replyTicketAction}
          fields={{ ticketId: ticket.ticketId }}
          submitLabel="Post"
        >
          <div className="heimdall-field">
            <label htmlFor="reply-body">Message</label>
            <textarea id="reply-body" name="body" required rows={5} />
          </div>
          <div className="heimdall-field">
            <label htmlFor="reply-visibility">Visibility</label>
            <select id="reply-visibility" name="visibility" defaultValue="public">
              <option value="public">Public reply (sent to the customer)</option>
              <option value="internal">Internal note (never returned to the customer)</option>
            </select>
          </div>
        </ActionForm>
      </section>

      <section className="heimdall-card" aria-labelledby="triage">
        <h2 id="triage">Triage</h2>
        <ActionForm
          action={assignTicketAction}
          fields={{ ticketId: ticket.ticketId }}
          submitLabel="Assign"
        >
          <div className="heimdall-field">
            <label htmlFor="assignee">Assignee account id (empty unassigns)</label>
            <input
              id="assignee"
              name="assigneeAccountId"
              defaultValue={ticket.assigneeAccountId ?? ''}
              maxLength={200}
            />
          </div>
        </ActionForm>
        <ActionForm
          action={setTicketStatusAction}
          fields={{ ticketId: ticket.ticketId }}
          submitLabel="Update status"
        >
          <div className="heimdall-field">
            <label htmlFor="status">Status</label>
            <select id="status" name="status" defaultValue={ticket.status}>
              {TRANSITIONS.map((status) => (
                <option key={status} value={status}>
                  {status}
                </option>
              ))}
            </select>
          </div>
        </ActionForm>
      </section>

      <section className="heimdall-card" aria-labelledby="audit">
        <h2 id="audit">History</h2>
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
    </>
  );
}
