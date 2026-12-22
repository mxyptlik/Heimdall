import Link from 'next/link';
import { getOperatorSession, operatorApi } from '@/lib/operator-session';

export const metadata = { title: 'Support inbox', robots: { index: false, follow: false } };

interface OperatorTicket {
  readonly ticketId: string;
  readonly workspaceId: string;
  readonly subject: string;
  readonly category: string;
  readonly status: string;
  readonly priority: string;
  readonly assigneeAccountId: string | null;
  readonly unreadForOperator: boolean;
  readonly updatedAt: string;
}

/**
 * Operator support inbox (FE067). New and unassigned tickets sort first. The
 * gateway returns the operator projection here; nothing on this page is visible
 * to a customer, and no customer-facing route can reach it (separate domain).
 */
export default async function AdminSupportPage({
  searchParams,
}: {
  searchParams: Promise<{ status?: string; unassigned?: string }>;
}) {
  const params = await searchParams;
  const session = await getOperatorSession();
  if (!session) return null;

  const query = new URLSearchParams();
  if (params.status) query.set('status', params.status);
  if (params.unassigned === 'true') query.set('unassigned', 'true');
  const suffix = query.size > 0 ? `?${query.toString()}` : '';
  const listed = await operatorApi<{ items: readonly OperatorTicket[]; total: number }>(
    `/console/v1/operator/support/tickets${suffix}`,
    { session },
  );
  const tickets = listed.ok ? listed.value.items : [];

  return (
    <>
      <h1>Support inbox</h1>
      <p className="heimdall-lede">
        Tickets from every workspace. Internal notes you write here are never returned to a
        customer.
      </p>
      <nav aria-label="Filters">
        <ul className="heimdall-inline-list">
          <li>
            <Link href="/admin/support">All</Link>
          </li>
          <li>
            <Link href="/admin/support?unassigned=true">Unassigned</Link>
          </li>
          <li>
            <Link href="/admin/support?status=open">Open</Link>
          </li>
          <li>
            <Link href="/admin/support?status=waiting_on_customer">Waiting on customer</Link>
          </li>
          <li>
            <Link href="/admin/support?status=resolved">Resolved</Link>
          </li>
        </ul>
      </nav>

      {!listed.ok ? (
        <div className="heimdall-notice" role="alert">
          {listed.message}
        </div>
      ) : null}
      {listed.ok && tickets.length === 0 ? (
        <p role="status">No tickets match this filter.</p>
      ) : null}
      {listed.ok && tickets.length > 0 ? (
        <table tabIndex={0}>
          <caption>{tickets.length} tickets</caption>
          <thead>
            <tr>
              <th scope="col">Subject</th>
              <th scope="col">Workspace</th>
              <th scope="col">Status</th>
              <th scope="col">Priority</th>
              <th scope="col">Assignee</th>
              <th scope="col">Updated</th>
            </tr>
          </thead>
          <tbody>
            {tickets.map((ticket) => (
              <tr key={ticket.ticketId}>
                <td>
                  <Link href={`/admin/support/${encodeURIComponent(ticket.ticketId)}`}>
                    {ticket.subject}
                    {ticket.unreadForOperator ? ' · new' : ''}
                  </Link>
                </td>
                <td>{ticket.workspaceId}</td>
                <td>{ticket.status}</td>
                <td>{ticket.priority}</td>
                <td>{ticket.assigneeAccountId ?? 'unassigned'}</td>
                <td>{new Date(ticket.updatedAt).toISOString().slice(0, 16).replace('T', ' ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </>
  );
}
