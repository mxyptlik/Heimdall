// Support Postgres adapter (FE066). All queries are parameterized and scoped
// by workspace or ticket id; the store never returns internal notes to a
// customer-facing query because the caller passes an explicit visibility
// filter. Every multi-row mutation is a transaction.
import type pg from 'pg';
import { withTransaction } from '../../../platform/db.js';
import type {
  AuthorKind,
  MessageVisibility,
  TicketCategory,
  TicketPriority,
  TicketStatus,
} from '../domain/support.js';

export interface TicketRow {
  readonly ticketId: string;
  readonly workspaceId: string;
  readonly createdByAccountId: string;
  readonly subject: string;
  readonly category: TicketCategory;
  readonly status: TicketStatus;
  readonly priority: TicketPriority;
  readonly assigneeAccountId: string | null;
  readonly applicationId: string | null;
  readonly requestId: string | null;
  readonly unreadForCustomer: number;
  readonly unreadForOperator: boolean;
  readonly createdAt: string;
  readonly updatedAt: string;
  readonly resolvedAt: string | null;
  readonly closedAt: string | null;
}

export interface MessageRow {
  readonly messageId: string;
  readonly ticketId: string;
  readonly authorAccountId: string;
  readonly authorKind: AuthorKind;
  readonly visibility: MessageVisibility;
  readonly body: string;
  readonly createdAt: string;
}

export interface EventRow {
  readonly eventId: string;
  readonly ticketId: string;
  readonly actorAccountId: string | null;
  readonly kind: string;
  readonly fromValue: string | null;
  readonly toValue: string | null;
  readonly createdAt: string;
}

export interface TicketDetail {
  readonly ticket: TicketRow;
  readonly messages: readonly MessageRow[];
  readonly events: readonly EventRow[];
}

export interface CreateTicketInput {
  readonly ticketId: string;
  readonly workspaceId: string;
  readonly accountId: string;
  readonly subject: string;
  readonly category: TicketCategory;
  readonly description: string;
  readonly applicationId: string | null;
  readonly requestId: string | null;
  readonly priority: TicketPriority;
  readonly idempotencyKey: string;
  readonly eventId: string;
  readonly messageId: string;
  readonly dedupeKey: string;
  readonly notifyRecipient: string | null;
  readonly suppress: boolean;
}

export interface TicketListQuery {
  readonly workspaceId?: string;
  readonly creatorAccountId?: string;
  readonly status?: TicketStatus;
  readonly assigneeAccountId?: string | null;
  readonly unassignedOnly?: boolean;
  readonly unreadForOperatorOnly?: boolean;
  readonly limit: number;
  readonly offset: number;
}

export interface SupportStore {
  createTicket(input: CreateTicketInput): Promise<{ ticket: TicketRow; created: boolean }>;
  getTicket(ticketId: string): Promise<TicketRow | null>;
  getDetailForCustomer(
    ticketId: string,
    workspaceId: string,
    creatorAccountId: string,
    workspaceWide: boolean,
  ): Promise<TicketDetail | null>;
  getDetailForOperator(ticketId: string): Promise<TicketDetail | null>;
  list(query: TicketListQuery): Promise<{ items: TicketRow[]; total: number }>;
  addMessage(input: {
    messageId: string;
    ticketId: string;
    accountId: string;
    authorKind: AuthorKind;
    visibility: MessageVisibility;
    body: string;
    eventId: string;
    eventKind: 'replied' | 'note';
    nextStatus: TicketStatus;
    reopen: boolean;
    setUnreadOperator: boolean;
    incrementCustomerUnread: number;
    dedupeKey: string | null;
    notifyRecipient: string | null;
    suppress: boolean;
  }): Promise<void>;
  mutate(input: {
    ticketId: string;
    eventId: string;
    kind: 'assigned' | 'unassigned' | 'status_changed' | 'reopened';
    actorAccountId: string;
    fromValue: string | null;
    toValue: string | null;
    status?: TicketStatus;
    assigneeAccountId?: string | null;
  }): Promise<TicketRow>;
  claimPendingNotifications(
    limit: number,
  ): Promise<
    { outboxId: string; ticketId: string; kind: string; recipient: string; attempts: number }[]
  >;
  markNotificationSent(outboxId: string): Promise<void>;
  markNotificationFailed(outboxId: string, error: string): Promise<void>;
  markCustomerRead(workspaceId: string, ticketId: string): Promise<void>;
}

function toTicket(row: Record<string, unknown>): TicketRow {
  return {
    ticketId: row['id'] as string,
    workspaceId: row['workspace_id'] as string,
    createdByAccountId: row['created_by_account_id'] as string,
    subject: row['subject'] as string,
    category: row['category'] as TicketCategory,
    status: row['status'] as TicketStatus,
    priority: row['priority'] as TicketPriority,
    assigneeAccountId: (row['assignee_account_id'] as string | null) ?? null,
    applicationId: (row['application_id'] as string | null) ?? null,
    requestId: (row['request_id'] as string | null) ?? null,
    unreadForCustomer: Number(row['unread_for_customer']),
    unreadForOperator: Boolean(row['unread_for_operator']),
    createdAt: new Date(row['created_at'] as string).toISOString(),
    updatedAt: new Date(row['updated_at'] as string).toISOString(),
    resolvedAt: row['resolved_at'] ? new Date(row['resolved_at'] as string).toISOString() : null,
    closedAt: row['closed_at'] ? new Date(row['closed_at'] as string).toISOString() : null,
  };
}

function toMessage(row: Record<string, unknown>): MessageRow {
  return {
    messageId: row['id'] as string,
    ticketId: row['ticket_id'] as string,
    authorAccountId: row['author_account_id'] as string,
    authorKind: row['author_kind'] as AuthorKind,
    visibility: row['visibility'] as MessageVisibility,
    body: row['body'] as string,
    createdAt: new Date(row['created_at'] as string).toISOString(),
  };
}

function toEvent(row: Record<string, unknown>): EventRow {
  return {
    eventId: row['id'] as string,
    ticketId: row['ticket_id'] as string,
    actorAccountId: (row['actor_account_id'] as string | null) ?? null,
    kind: row['kind'] as string,
    fromValue: (row['from_value'] as string | null) ?? null,
    toValue: (row['to_value'] as string | null) ?? null,
    createdAt: new Date(row['created_at'] as string).toISOString(),
  };
}

export function createSupportStore(pool: pg.Pool): SupportStore {
  return {
    async createTicket(input) {
      return withTransaction(pool, async (client) => {
        // Idempotent creation: the same (workspace, idempotency-key) returns the
        // existing ticket instead of a duplicate.
        const existing = await client.query(
          `SELECT * FROM support.tickets WHERE workspace_id = $1 AND idempotency_key = $2`,
          [input.workspaceId, input.idempotencyKey],
        );
        if (existing.rowCount && existing.rows[0]) {
          return { ticket: toTicket(existing.rows[0] as Record<string, unknown>), created: false };
        }
        const inserted = await client.query(
          `INSERT INTO support.tickets
             (id, workspace_id, created_by_account_id, subject, category, description,
              application_id, request_id, priority, idempotency_key)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
           RETURNING *`,
          [
            input.ticketId,
            input.workspaceId,
            input.accountId,
            input.subject,
            input.category,
            input.description,
            input.applicationId,
            input.requestId,
            input.priority,
            input.idempotencyKey,
          ],
        );
        await client.query(
          `INSERT INTO support.messages
             (id, ticket_id, author_account_id, author_kind, visibility, body)
           VALUES ($1,$2,$3,'customer','public',$4)`,
          [input.messageId, input.ticketId, input.accountId, input.description],
        );
        await client.query(
          `INSERT INTO support.events (id, ticket_id, actor_account_id, kind, to_value)
           VALUES ($1,$2,$3,'created','open')`,
          [input.eventId, input.ticketId, input.accountId],
        );
        if (input.dedupeKey !== null) {
          await client.query(
            `INSERT INTO support.notification_outbox
               (id, dedupe_key, ticket_id, kind, recipient, payload, status)
             VALUES ($1,$2,$3,'ticket_created',$4,$5,$6)
             ON CONFLICT (dedupe_key) DO NOTHING`,
            [
              `out_${input.eventId}`,
              input.dedupeKey,
              input.ticketId,
              input.notifyRecipient ?? '',
              JSON.stringify({ subject: input.subject, category: input.category }),
              input.suppress ? 'suppressed' : 'pending',
            ],
          );
        }
        return { ticket: toTicket(inserted.rows[0] as Record<string, unknown>), created: true };
      });
    },

    async getTicket(ticketId) {
      const result = await pool.query(`SELECT * FROM support.tickets WHERE id = $1`, [ticketId]);
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? toTicket(row) : null;
    },

    async getDetailForCustomer(ticketId, workspaceId, creatorAccountId, workspaceWide) {
      const ticket = await pool.query(
        `SELECT * FROM support.tickets WHERE id = $1 AND workspace_id = $2`,
        [ticketId, workspaceId],
      );
      const row = ticket.rows[0] as Record<string, unknown> | undefined;
      if (!row) return null;
      // Creator ownership unless the caller holds an explicitly scoped
      // workspace-wide read permission.
      if (!workspaceWide && row['created_by_account_id'] !== creatorAccountId) return null;
      // Public messages only: an internal note must never reach here.
      const messages = await pool.query(
        `SELECT * FROM support.messages
          WHERE ticket_id = $1 AND visibility = 'public'
          ORDER BY created_at ASC`,
        [ticketId],
      );
      const events = await pool.query(
        `SELECT * FROM support.events WHERE ticket_id = $1 ORDER BY created_at ASC`,
        [ticketId],
      );
      return {
        ticket: toTicket(row),
        messages: messages.rows.map((r) => toMessage(r as Record<string, unknown>)),
        events: events.rows.map((r) => toEvent(r as Record<string, unknown>)),
      };
    },

    async getDetailForOperator(ticketId) {
      const ticket = await pool.query(`SELECT * FROM support.tickets WHERE id = $1`, [ticketId]);
      const row = ticket.rows[0] as Record<string, unknown> | undefined;
      if (!row) return null;
      const messages = await pool.query(
        `SELECT * FROM support.messages WHERE ticket_id = $1 ORDER BY created_at ASC`,
        [ticketId],
      );
      const events = await pool.query(
        `SELECT * FROM support.events WHERE ticket_id = $1 ORDER BY created_at ASC`,
        [ticketId],
      );
      return {
        ticket: toTicket(row),
        messages: messages.rows.map((r) => toMessage(r as Record<string, unknown>)),
        events: events.rows.map((r) => toEvent(r as Record<string, unknown>)),
      };
    },

    async list(query) {
      const conditions: string[] = [];
      const values: unknown[] = [];
      const add = (clause: string, value: unknown) => {
        values.push(value);
        conditions.push(clause.replace('?', `$${values.length}`));
      };
      if (query.workspaceId !== undefined) add('workspace_id = ?', query.workspaceId);
      if (query.creatorAccountId !== undefined)
        add('created_by_account_id = ?', query.creatorAccountId);
      if (query.status !== undefined) add('status = ?', query.status);
      if (query.assigneeAccountId !== undefined) {
        if (query.assigneeAccountId === null) {
          conditions.push('assignee_account_id IS NULL');
        } else {
          add('assignee_account_id = ?', query.assigneeAccountId);
        }
      }
      if (query.unassignedOnly) conditions.push('assignee_account_id IS NULL');
      if (query.unreadForOperatorOnly) conditions.push('unread_for_operator = TRUE');
      const where = conditions.length > 0 ? `WHERE ${conditions.join(' AND ')}` : '';
      const total = await pool.query(
        `SELECT count(*)::int AS n FROM support.tickets ${where}`,
        values,
      );
      values.push(query.limit);
      const limitPlaceholder = `$${values.length}`;
      values.push(query.offset);
      const offsetPlaceholder = `$${values.length}`;
      const items = await pool.query(
        `SELECT * FROM support.tickets ${where}
          ORDER BY (assignee_account_id IS NULL) DESC, created_at DESC
          LIMIT ${limitPlaceholder} OFFSET ${offsetPlaceholder}`,
        values,
      );
      return {
        items: items.rows.map((r) => toTicket(r as Record<string, unknown>)),
        total: Number((total.rows[0] as { n: number }).n),
      };
    },

    async addMessage(input) {
      await withTransaction(pool, async (client) => {
        await client.query(
          `INSERT INTO support.messages
             (id, ticket_id, author_account_id, author_kind, visibility, body)
           VALUES ($1,$2,$3,$4,$5,$6)`,
          [
            input.messageId,
            input.ticketId,
            input.accountId,
            input.authorKind,
            input.visibility,
            input.body,
          ],
        );
        await client.query(
          `INSERT INTO support.events (id, ticket_id, actor_account_id, kind, to_value)
           VALUES ($1,$2,$3,$4,$5)`,
          [input.eventId, input.ticketId, input.accountId, input.eventKind, input.visibility],
        );
        await client.query(
          `UPDATE support.tickets
              SET status = $2,
                  updated_at = now(),
                  unread_for_customer = unread_for_customer + $3,
                  unread_for_operator = $4,
                  resolved_at = CASE WHEN $2 = 'resolved' THEN now()
                                     WHEN $5 THEN NULL ELSE resolved_at END,
                  closed_at = CASE WHEN $2 = 'closed' THEN now()
                                    WHEN $5 THEN NULL ELSE closed_at END
            WHERE id = $1`,
          [
            input.ticketId,
            input.nextStatus,
            input.incrementCustomerUnread,
            input.setUnreadOperator,
            input.reopen,
          ],
        );
        if (input.dedupeKey !== null) {
          await client.query(
            `INSERT INTO support.notification_outbox
               (id, dedupe_key, ticket_id, kind, recipient, payload, status)
             VALUES ($1,$2,$3,$4,$5,$6,$7)
             ON CONFLICT (dedupe_key) DO NOTHING`,
            [
              `out_${input.eventId}`,
              input.dedupeKey,
              input.ticketId,
              input.authorKind === 'customer' ? 'customer_replied' : 'operator_replied',
              input.notifyRecipient ?? '',
              JSON.stringify({}),
              input.suppress ? 'suppressed' : 'pending',
            ],
          );
        }
      });
    },

    async mutate(input) {
      return withTransaction(pool, async (client) => {
        const rows = await client.query(
          `UPDATE support.tickets
              SET status = COALESCE($2, status),
                  assignee_account_id = CASE WHEN $3::boolean THEN $4
                                             ELSE assignee_account_id END,
                  updated_at = now(),
                  unread_for_operator = CASE WHEN $2 = 'in_progress' THEN FALSE
                                             ELSE unread_for_operator END,
                  resolved_at = CASE WHEN $2 = 'resolved' THEN now()
                                     ELSE resolved_at END,
                  closed_at = CASE WHEN $2 = 'closed' THEN now()
                                   ELSE closed_at END
            WHERE id = $1
            RETURNING *`,
          [
            input.ticketId,
            input.status ?? null,
            input.assigneeAccountId !== undefined,
            input.assigneeAccountId ?? null,
          ],
        );
        await client.query(
          `INSERT INTO support.events (id, ticket_id, actor_account_id, kind, from_value, to_value)
           VALUES ($1,$2,$3,$4,$5,$6)`,
          [
            input.eventId,
            input.ticketId,
            input.actorAccountId,
            input.kind,
            input.fromValue,
            input.toValue,
          ],
        );
        return toTicket(rows.rows[0] as Record<string, unknown>);
      });
    },

    async claimPendingNotifications(limit) {
      const result = await pool.query(
        `UPDATE support.notification_outbox
            SET attempts = attempts + 1
          WHERE id IN (
            SELECT id FROM support.notification_outbox
             WHERE status = 'pending' AND available_at <= now()
             ORDER BY created_at ASC
             LIMIT $1
             FOR UPDATE SKIP LOCKED
          )
          RETURNING id, ticket_id, kind, recipient, attempts`,
        [limit],
      );
      return result.rows.map((row) => {
        const r = row as Record<string, unknown>;
        return {
          outboxId: r['id'] as string,
          ticketId: r['ticket_id'] as string,
          kind: r['kind'] as string,
          recipient: r['recipient'] as string,
          attempts: Number(r['attempts']),
        };
      });
    },

    async markNotificationSent(outboxId) {
      await pool.query(
        `UPDATE support.notification_outbox
            SET status = 'sent', sent_at = now(), last_error = NULL
          WHERE id = $1`,
        [outboxId],
      );
    },

    async markNotificationFailed(outboxId, error) {
      // Bounded retry: once attempts reach max_attempts the row is failed and
      // stays visible to operators instead of being dropped.
      await pool.query(
        `UPDATE support.notification_outbox
            SET status = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'pending' END,
                last_error = $2,
                available_at = now() + (interval '1 second' * power(2, attempts))
          WHERE id = $1`,
        [outboxId, error.slice(0, 500)],
      );
    },

    async markCustomerRead(workspaceId, ticketId) {
      await pool.query(
        `UPDATE support.tickets SET unread_for_customer = 0
          WHERE id = $1 AND workspace_id = $2`,
        [ticketId, workspaceId],
      );
    },
  };
}
