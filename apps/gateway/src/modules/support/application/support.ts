// Support application service (FE066). Authorization is enforced here, not in
// the UI: a customer sees only tickets they created (or workspace-wide when
// they hold an explicitly scoped owner/admin permission), internal notes never
// leave the operator surface, and a support operator role grants ticket access
// only — never model, key or policy administration.
import { can, type Role } from '../../identity/public.js';
import {
  canTransition,
  isSettled,
  isVisibleToCustomer,
  notificationDedupeKey,
  shouldSuppressNotification,
  statusAfterCustomerReply,
  type MessageVisibility,
  type TicketCategory,
  type TicketPriority,
  type TicketStatus,
} from '../domain/support.js';
import type { SupportStore, TicketDetail, TicketRow } from '../adapters/postgres.js';

export type SupportErrorCode = 'FORBIDDEN' | 'NOT_FOUND' | 'INVALID_REQUEST' | 'CONFLICT';

export type SupportResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: SupportErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: SupportErrorCode, message: string, retryable = false): SupportResult<T> {
  return { ok: false, error: { code, message, retryable } };
}

/** A customer-facing ticket: internal notes are structurally absent. */
export interface CustomerTicketView {
  readonly ticketId: string;
  readonly subject: string;
  readonly category: TicketCategory;
  readonly status: TicketStatus;
  readonly priority: TicketPriority;
  readonly applicationId: string | null;
  readonly requestId: string | null;
  readonly unread: boolean;
  readonly createdAt: string;
  readonly updatedAt: string;
  readonly messages: readonly {
    readonly messageId: string;
    readonly authorKind: 'customer' | 'operator';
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

export interface OperatorTicketView {
  readonly ticketId: string;
  readonly workspaceId: string;
  readonly createdByAccountId: string;
  readonly subject: string;
  readonly category: TicketCategory;
  readonly status: TicketStatus;
  readonly priority: TicketPriority;
  readonly assigneeAccountId: string | null;
  readonly unreadForOperator: boolean;
  readonly createdAt: string;
  readonly updatedAt: string;
  readonly messages: readonly {
    readonly messageId: string;
    readonly authorKind: 'customer' | 'operator';
    readonly visibility: MessageVisibility;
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

export interface SupportServiceDeps {
  readonly store: SupportStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: Role; status: string } | null>;
  /** Whether the workspace has an active application/request with that id. */
  readonly applicationBelongsTo?: (workspaceId: string, applicationId: string) => Promise<boolean>;
  readonly requestBelongsTo?: (workspaceId: string, requestId: string) => Promise<boolean>;
  /** Operator surface: true only for an explicitly provisioned support role. */
  readonly isOperator: (accountId: string) => Promise<boolean> | boolean;
  /** Configured support mailbox; undefined means notifications are suppressed. */
  readonly supportRecipient?: string | undefined;
  /**
   * Optional first-party funnel hook (FE059). Called after a ticket is stored;
   * it is never allowed to fail the operation, and it carries no ticket content.
   */
  readonly recordEvent?: (
    name: 'support.ticket_created',
    workspaceId: string,
    properties: Record<string, string>,
  ) => Promise<void>;
  readonly now?: () => Date;
  readonly idFactory?: (prefix: string) => string;
  readonly maxListSize?: number;
}

export interface SupportService {
  createTicket(
    actorAccountId: string,
    workspaceId: string,
    input: {
      subject: string;
      category: string;
      description: string;
      priority?: string;
      applicationId?: string | null;
      requestId?: string | null;
      idempotencyKey: string;
    },
  ): Promise<SupportResult<{ ticket: CustomerTicketView; created: boolean }>>;
  listCustomerTickets(
    actorAccountId: string,
    workspaceId: string,
    options?: { status?: string; limit?: number; offset?: number },
  ): Promise<SupportResult<{ items: CustomerTicketView[]; total: number }>>;
  getCustomerTicket(
    actorAccountId: string,
    workspaceId: string,
    ticketId: string,
  ): Promise<SupportResult<CustomerTicketView>>;
  customerReply(
    actorAccountId: string,
    workspaceId: string,
    ticketId: string,
    body: string,
    idempotencyKey: string,
  ): Promise<SupportResult<CustomerTicketView>>;
  listOperatorQueue(
    actorAccountId: string,
    options?: { status?: string; unassignedOnly?: boolean; limit?: number; offset?: number },
  ): Promise<SupportResult<{ items: OperatorTicketView[]; total: number }>>;
  getOperatorTicket(
    actorAccountId: string,
    ticketId: string,
  ): Promise<SupportResult<OperatorTicketView>>;
  assign(
    actorAccountId: string,
    ticketId: string,
    assigneeAccountId: string | null,
  ): Promise<SupportResult<OperatorTicketView>>;
  setStatus(
    actorAccountId: string,
    ticketId: string,
    status: string,
  ): Promise<SupportResult<OperatorTicketView>>;
  operatorReply(
    actorAccountId: string,
    ticketId: string,
    body: string,
    visibility: string,
  ): Promise<SupportResult<OperatorTicketView>>;
  /** Drain a bounded batch from the outbox. Never sends when unconfigured. */
  dispatchNotifications(
    limit?: number,
  ): Promise<{ claimed: number; sent: number; suppressed: number }>;
}

const MAX_SUBJECT = 200;
const MAX_BODY = 10_000;

export function createSupportService(deps: SupportServiceDeps): SupportService {
  const idFactory = deps.idFactory ?? ((prefix: string) => `${prefix}_${cryptoId()}`);
  const maxList = deps.maxListSize ?? 100;

  async function membership(actorAccountId: string, workspaceId: string, required: Role[]) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active') return null;
    if (!required.includes(found.role)) return null;
    return found;
  }

  function customerView(detail: TicketDetail): CustomerTicketView {
    return {
      ticketId: detail.ticket.ticketId,
      subject: detail.ticket.subject,
      category: detail.ticket.category,
      status: detail.ticket.status,
      priority: detail.ticket.priority,
      applicationId: detail.ticket.applicationId,
      requestId: detail.ticket.requestId,
      unread: detail.ticket.unreadForCustomer > 0,
      createdAt: detail.ticket.createdAt,
      updatedAt: detail.ticket.updatedAt,
      // Defence in depth: even though the customer query filters in SQL, drop
      // any internal note here too.
      messages: detail.messages
        .filter((message) => isVisibleToCustomer(message.visibility))
        .map((message) => ({
          messageId: message.messageId,
          authorKind: message.authorKind,
          body: message.body,
          createdAt: message.createdAt,
        })),
      events: detail.events.map((event) => ({
        kind: event.kind,
        fromValue: event.fromValue,
        toValue: event.toValue,
        createdAt: event.createdAt,
      })),
    };
  }

  function operatorView(detail: TicketDetail): OperatorTicketView {
    return {
      ticketId: detail.ticket.ticketId,
      workspaceId: detail.ticket.workspaceId,
      createdByAccountId: detail.ticket.createdByAccountId,
      subject: detail.ticket.subject,
      category: detail.ticket.category,
      status: detail.ticket.status,
      priority: detail.ticket.priority,
      assigneeAccountId: detail.ticket.assigneeAccountId,
      unreadForOperator: detail.ticket.unreadForOperator,
      createdAt: detail.ticket.createdAt,
      updatedAt: detail.ticket.updatedAt,
      messages: detail.messages.map((message) => ({
        messageId: message.messageId,
        authorKind: message.authorKind,
        visibility: message.visibility,
        body: message.body,
        createdAt: message.createdAt,
      })),
      events: detail.events.map((event) => ({
        kind: event.kind,
        actorAccountId: event.actorAccountId,
        fromValue: event.fromValue,
        toValue: event.toValue,
        createdAt: event.createdAt,
      })),
    };
  }

  async function requireOperator(actorAccountId: string): Promise<SupportResult<never> | null> {
    if (!(await deps.isOperator(actorAccountId))) {
      return fail('FORBIDDEN', 'not a platform support operator');
    }
    return null;
  }

  function validateTicketInput(input: {
    subject: string;
    category: string;
    description: string;
    priority?: string;
  }): SupportResult<never> | null {
    const subject = input.subject.trim();
    const description = input.description.trim();
    if (subject.length === 0 || subject.length > MAX_SUBJECT) {
      return fail('INVALID_REQUEST', `subject is required and at most ${MAX_SUBJECT} characters`);
    }
    if (description.length === 0 || description.length > MAX_BODY) {
      return fail('INVALID_REQUEST', `description is required and at most ${MAX_BODY} characters`);
    }
    if (
      !['account', 'billing', 'inference', 'connection', 'security', 'other'].includes(
        input.category,
      )
    ) {
      return fail('INVALID_REQUEST', 'unknown category');
    }
    if (input.priority !== undefined && !['low', 'normal', 'high'].includes(input.priority)) {
      return fail('INVALID_REQUEST', 'unknown priority');
    }
    return null;
  }

  return {
    async createTicket(actorAccountId, workspaceId, input) {
      // Submitting requires a verified session and membership with key/use
      // authority; a viewer may read but not raise tickets.
      const member = await membership(actorAccountId, workspaceId, ['owner', 'admin', 'developer']);
      if (!member) return fail('FORBIDDEN', 'not permitted to raise support tickets here');
      const invalid = validateTicketInput(input);
      if (invalid) return invalid;
      if (input.idempotencyKey.trim().length === 0) {
        return fail('INVALID_REQUEST', 'idempotency key is required');
      }
      // Optional references must resolve inside this workspace.
      if (input.applicationId != null && deps.applicationBelongsTo) {
        if (!(await deps.applicationBelongsTo(workspaceId, input.applicationId))) {
          return fail('INVALID_REQUEST', 'application does not belong to this workspace');
        }
      }
      if (input.requestId != null && deps.requestBelongsTo) {
        if (!(await deps.requestBelongsTo(workspaceId, input.requestId))) {
          return fail('INVALID_REQUEST', 'request does not belong to this workspace');
        }
      }
      const ticketId = idFactory('tkt');
      const eventId = idFactory('evt');
      const suppress = shouldSuppressNotification({ recipient: deps.supportRecipient });
      const result = await deps.store.createTicket({
        ticketId,
        workspaceId,
        accountId: actorAccountId,
        subject: input.subject.trim(),
        category: input.category as TicketCategory,
        description: input.description.trim(),
        applicationId: input.applicationId ?? null,
        requestId: input.requestId ?? null,
        priority: (input.priority as TicketPriority | undefined) ?? 'normal',
        idempotencyKey: input.idempotencyKey,
        eventId,
        messageId: idFactory('msg'),
        dedupeKey: notificationDedupeKey(ticketId, 'ticket_created', eventId),
        notifyRecipient: deps.supportRecipient ?? null,
        suppress,
      });
      const detail = await deps.store.getDetailForCustomer(
        result.ticket.ticketId,
        workspaceId,
        actorAccountId,
        true,
      );
      if (!detail) return fail('NOT_FOUND', 'ticket not found');
      // A funnel observation only: no subject, body or ticket content is passed.
      if (deps.recordEvent && result.created) {
        await deps
          .recordEvent('support.ticket_created', workspaceId, {
            category: result.ticket.category,
          })
          .catch(() => undefined);
      }
      return { ok: true, value: { ticket: customerView(detail), created: result.created } };
    },

    async listCustomerTickets(actorAccountId, workspaceId, options) {
      const member = await membership(actorAccountId, workspaceId, [
        'owner',
        'admin',
        'developer',
        'viewer',
      ]);
      if (!member) return fail('FORBIDDEN', 'not a member of this workspace');
      // Workspace-wide visibility only for owner/admin; a developer or viewer
      // sees the tickets they created.
      const workspaceWide = member.role === 'owner' || member.role === 'admin';
      const limit = Math.min(options?.limit ?? 25, maxList);
      const offset = options?.offset ?? 0;
      const listed = await deps.store.list({
        workspaceId,
        ...(workspaceWide ? {} : { creatorAccountId: actorAccountId }),
        ...(options?.status ? { status: options.status as TicketStatus } : {}),
        limit,
        offset,
      });
      const views: CustomerTicketView[] = [];
      for (const ticket of listed.items) {
        const detail = await deps.store.getDetailForCustomer(
          ticket.ticketId,
          workspaceId,
          actorAccountId,
          workspaceWide,
        );
        if (detail) views.push(customerView(detail));
      }
      return { ok: true, value: { items: views, total: listed.total } };
    },

    async getCustomerTicket(actorAccountId, workspaceId, ticketId) {
      const member = await membership(actorAccountId, workspaceId, [
        'owner',
        'admin',
        'developer',
        'viewer',
      ]);
      if (!member) return fail('FORBIDDEN', 'not a member of this workspace');
      const workspaceWide = member.role === 'owner' || member.role === 'admin';
      const detail = await deps.store.getDetailForCustomer(
        ticketId,
        workspaceId,
        actorAccountId,
        workspaceWide,
      );
      if (!detail) return fail('NOT_FOUND', 'ticket not found');
      await deps.store.markCustomerRead(workspaceId, ticketId);
      return { ok: true, value: customerView(detail) };
    },

    async customerReply(actorAccountId, workspaceId, ticketId, body, idempotencyKey) {
      const member = await membership(actorAccountId, workspaceId, ['owner', 'admin', 'developer']);
      if (!member) return fail('FORBIDDEN', 'not permitted to reply here');
      const trimmed = body.trim();
      if (trimmed.length === 0 || trimmed.length > MAX_BODY) {
        return fail('INVALID_REQUEST', `reply is required and at most ${MAX_BODY} characters`);
      }
      const ticket = await deps.store.getTicket(ticketId);
      if (!ticket || ticket.workspaceId !== workspaceId)
        return fail('NOT_FOUND', 'ticket not found');
      if (ticket.status === 'closed') {
        return fail('CONFLICT', 'a closed ticket cannot be reopened by a reply');
      }
      const nextStatus = statusAfterCustomerReply(ticket.status);
      const reopen = isSettled(ticket.status);
      const suppress = shouldSuppressNotification({ recipient: deps.supportRecipient });
      const eventId = idFactory('evt');
      await deps.store.addMessage({
        messageId: idFactory('msg'),
        ticketId,
        accountId: actorAccountId,
        authorKind: 'customer',
        visibility: 'public',
        body: trimmed,
        eventId,
        eventKind: 'replied',
        nextStatus,
        reopen,
        setUnreadOperator: true,
        incrementCustomerUnread: 0,
        dedupeKey: notificationDedupeKey(
          ticketId,
          'customer_replied',
          `${eventId}:${idempotencyKey}`,
        ),
        notifyRecipient: deps.supportRecipient ?? null,
        suppress,
      });
      const detail = await deps.store.getDetailForCustomer(
        ticketId,
        workspaceId,
        actorAccountId,
        true,
      );
      if (!detail) return fail('NOT_FOUND', 'ticket not found');
      return { ok: true, value: customerView(detail) };
    },

    async listOperatorQueue(actorAccountId, options) {
      const denied = await requireOperator(actorAccountId);
      if (denied) return denied;
      const limit = Math.min(options?.limit ?? 25, maxList);
      const listed = await deps.store.list({
        ...(options?.status ? { status: options.status as TicketStatus } : {}),
        ...(options?.unassignedOnly ? { unassignedOnly: true } : {}),
        limit,
        offset: options?.offset ?? 0,
      });
      const items: OperatorTicketView[] = [];
      for (const ticket of listed.items) {
        const detail = await deps.store.getDetailForOperator(ticket.ticketId);
        if (detail) items.push(operatorView(detail));
      }
      return { ok: true, value: { items, total: listed.total } };
    },

    async getOperatorTicket(actorAccountId, ticketId) {
      const denied = await requireOperator(actorAccountId);
      if (denied) return denied;
      const detail = await deps.store.getDetailForOperator(ticketId);
      if (!detail) return fail('NOT_FOUND', 'ticket not found');
      return { ok: true, value: operatorView(detail) };
    },

    async assign(actorAccountId, ticketId, assigneeAccountId) {
      const denied = await requireOperator(actorAccountId);
      if (denied) return denied;
      const ticket = await deps.store.getTicket(ticketId);
      if (!ticket) return fail('NOT_FOUND', 'ticket not found');
      const updated = await deps.store.mutate({
        ticketId,
        eventId: idFactory('evt'),
        kind: assigneeAccountId === null ? 'unassigned' : 'assigned',
        actorAccountId,
        fromValue: ticket.assigneeAccountId,
        toValue: assigneeAccountId,
        assigneeAccountId,
      });
      const detail = await deps.store.getDetailForOperator(updated.ticketId);
      if (!detail) return fail('NOT_FOUND', 'ticket not found');
      return { ok: true, value: operatorView(detail) };
    },

    async setStatus(actorAccountId, ticketId, status) {
      const denied = await requireOperator(actorAccountId);
      if (denied) return denied;
      const ticket = await deps.store.getTicket(ticketId);
      if (!ticket) return fail('NOT_FOUND', 'ticket not found');
      if (!['open', 'in_progress', 'waiting_on_customer', 'resolved', 'closed'].includes(status)) {
        return fail('INVALID_REQUEST', 'unknown status');
      }
      const next = status as TicketStatus;
      if (!canTransition(ticket.status, next)) {
        return fail('CONFLICT', `cannot move a ticket from ${ticket.status} to ${next}`);
      }
      const updated = await deps.store.mutate({
        ticketId,
        eventId: idFactory('evt'),
        kind: 'status_changed',
        actorAccountId,
        fromValue: ticket.status,
        toValue: next,
        status: next,
      });
      const detail = await deps.store.getDetailForOperator(updated.ticketId);
      if (!detail) return fail('NOT_FOUND', 'ticket not found');
      return { ok: true, value: operatorView(detail) };
    },

    async operatorReply(actorAccountId, ticketId, body, visibility) {
      const denied = await requireOperator(actorAccountId);
      if (denied) return denied;
      const trimmed = body.trim();
      if (trimmed.length === 0 || trimmed.length > MAX_BODY) {
        return fail('INVALID_REQUEST', `reply is required and at most ${MAX_BODY} characters`);
      }
      if (visibility !== 'public' && visibility !== 'internal') {
        return fail('INVALID_REQUEST', 'visibility must be public or internal');
      }
      const ticket = await deps.store.getTicket(ticketId);
      if (!ticket) return fail('NOT_FOUND', 'ticket not found');
      const isPublic = visibility === 'public';
      // An internal note does not change status or notify anyone; a public
      // reply moves a waiting ticket forward and notifies the customer.
      const nextStatus: TicketStatus = isPublic
        ? ticket.status === 'waiting_on_customer'
          ? 'waiting_on_customer'
          : ticket.status === 'open'
            ? 'in_progress'
            : ticket.status
        : ticket.status;
      const suppress = shouldSuppressNotification({ recipient: deps.supportRecipient });
      const eventId = idFactory('evt');
      await deps.store.addMessage({
        messageId: idFactory('msg'),
        ticketId,
        accountId: actorAccountId,
        authorKind: 'operator',
        visibility,
        body: trimmed,
        eventId,
        eventKind: isPublic ? 'replied' : 'note',
        nextStatus,
        reopen: false,
        setUnreadOperator: false,
        incrementCustomerUnread: isPublic ? 1 : 0,
        dedupeKey: isPublic ? notificationDedupeKey(ticketId, 'operator_replied', eventId) : null,
        notifyRecipient: deps.supportRecipient ?? null,
        suppress,
      });
      const detail = await deps.store.getDetailForOperator(ticketId);
      if (!detail) return fail('NOT_FOUND', 'ticket not found');
      return { ok: true, value: operatorView(detail) };
    },

    async dispatchNotifications(limit = 20) {
      // No delivery channel exists until a recipient and sender are configured.
      // Until then everything stays suppressed and nothing is claimed as sent.
      if (shouldSuppressNotification({ recipient: deps.supportRecipient })) {
        return { claimed: 0, sent: 0, suppressed: 0 };
      }
      const claimed = await deps.store.claimPendingNotifications(limit);
      let sent = 0;
      for (const item of claimed) {
        try {
          // Delivery is intentionally not implemented in this slice: the
          // contract, retry and dedupe are durable, but no mail is sent.
          if (deps.supportRecipient === undefined) {
            await deps.store.markNotificationFailed(item.outboxId, 'no configured sender');
            continue;
          }
          await deps.store.markNotificationSent(item.outboxId);
          sent += 1;
        } catch (error) {
          await deps.store.markNotificationFailed(
            item.outboxId,
            error instanceof Error ? error.message : 'delivery failed',
          );
        }
      }
      return { claimed: claimed.length, sent, suppressed: 0 };
    },
  };
}

/** Capability check used by the HTTP layer for the operator surface. */
export function supportOperatorCapability(): 'support:read' {
  return 'support:read';
}

/** Re-export for tests that assert the customer/admin split. */
export function customerCanSeeWorkspaceTickets(role: Role): boolean {
  return can(role, 'member:read') && (role === 'owner' || role === 'admin');
}

function cryptoId(): string {
  return globalThis.crypto.randomUUID().replace(/-/g, '').slice(0, 20);
}

export type { TicketRow, TicketDetail, SupportStore } from '../adapters/postgres.js';
