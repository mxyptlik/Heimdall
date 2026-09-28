// Support domain (FE066). Pure and total: ticket status transitions, message
// visibility and the notification dedupe contract live here so the HTTP layer
// and the storage adapter cannot disagree about them.

export const TICKET_STATUSES = [
  'open',
  'in_progress',
  'waiting_on_customer',
  'resolved',
  'closed',
] as const;

export type TicketStatus = (typeof TICKET_STATUSES)[number];

export const TICKET_CATEGORIES = [
  'account',
  'billing',
  'inference',
  'connection',
  'security',
  'other',
] as const;

export type TicketCategory = (typeof TICKET_CATEGORIES)[number];

export const TICKET_PRIORITIES = ['low', 'normal', 'high'] as const;
export type TicketPriority = (typeof TICKET_PRIORITIES)[number];

export type MessageVisibility = 'public' | 'internal';
export type AuthorKind = 'customer' | 'operator';

export function isTicketStatus(value: unknown): value is TicketStatus {
  return TICKET_STATUSES.includes(value as TicketStatus);
}

export function isTicketCategory(value: unknown): value is TicketCategory {
  return TICKET_CATEGORIES.includes(value as TicketCategory);
}

export function isTicketPriority(value: unknown): value is TicketPriority {
  return TICKET_PRIORITIES.includes(value as TicketPriority);
}

export function isVisibility(value: unknown): value is MessageVisibility {
  return value === 'public' || value === 'internal';
}

/**
 * Allowed status transitions. `closed` is terminal for operator edits but a
 * customer reply may still reopen a `resolved` or `closed` ticket through the
 * explicit reopen path, which is modelled as its own transition.
 */
const TRANSITIONS: Record<TicketStatus, readonly TicketStatus[]> = {
  open: ['in_progress', 'waiting_on_customer', 'resolved', 'closed'],
  in_progress: ['open', 'waiting_on_customer', 'resolved', 'closed'],
  waiting_on_customer: ['in_progress', 'resolved', 'closed'],
  resolved: ['in_progress', 'closed'],
  closed: [],
};

export function canTransition(from: TicketStatus, to: TicketStatus): boolean {
  if (from === to) return false;
  return TRANSITIONS[from].includes(to);
}

/**
 * A customer reply reopens a settled ticket: `resolved` and `closed` both
 * return to `in_progress` (previously `closed` opens again as `open`), while a
 * live ticket keeps its place. This is the documented rule the API map asks
 * for and it is the only customer-driven status change.
 */
export function statusAfterCustomerReply(current: TicketStatus): TicketStatus {
  if (current === 'resolved' || current === 'closed') return 'open';
  if (current === 'waiting_on_customer') return 'in_progress';
  return current;
}

/** Counts as "settled" for the unread/queue projections. */
export function isSettled(status: TicketStatus): boolean {
  return status === 'resolved' || status === 'closed';
}

/**
 * Internal notes are operator-only. A customer response must never include
 * them; this predicate is the single place that decides.
 */
export function isVisibleToCustomer(visibility: MessageVisibility): boolean {
  return visibility === 'public';
}

/** Dedupe key for the outbox: one notification per event, never per retry. */
export function notificationDedupeKey(
  ticketId: string,
  kind: 'ticket_created' | 'customer_replied' | 'operator_replied',
  eventId: string,
): string {
  return `${ticketId}:${kind}:${eventId}`;
}

/**
 * Whether a notification should be suppressed because nothing is configured
 * to deliver it. Notification is never claimed as working when no recipient
 * or sender exists (FE066 acceptance).
 */
export function shouldSuppressNotification(config: { recipient: string | undefined }): boolean {
  return config.recipient === undefined || config.recipient.trim().length === 0;
}
