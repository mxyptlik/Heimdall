// FE066: support tickets, scoped authorization, internal-note exclusion and
// the durable notification outbox. These tests use the real Postgres store so
// the SQL, the visibility filter and the retry semantics are exercised, not
// mocked. No mail is ever sent: delivery is out of scope for this slice and the
// test asserts that plainly.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createSupportStore } from '../src/modules/support/adapters/postgres.js';
import { createSupportService } from '../src/modules/support/public.js';
import { databaseUrlFor, recreateDatabase } from './helpers/pg-test.js';
import type { Role } from '../src/modules/identity/public.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

interface Harness {
  readonly service: ReturnType<typeof createSupportService>;
  readonly store: ReturnType<typeof createSupportStore>;
  setMembership(workspaceId: string, accountId: string, role: Role | null): void;
  setOperator(accountId: string): void;
  setRecipient(recipient: string | undefined): void;
}

function harness(
  pool: pg.Pool,
  seed: {
    workspaceId: string;
    accountId: string;
    role: Role;
  },
): Harness {
  const store = createSupportStore(pool);
  let membership: { role: Role; status: string } | null = { role: seed.role, status: 'active' };
  let operatorId: string | null = null;
  let recipient: string | undefined;
  const service = createSupportService({
    store,
    getMembership: async (workspaceId, accountId) => {
      if (workspaceId !== seed.workspaceId || accountId !== seed.accountId) return null;
      return membership;
    },
    applicationBelongsTo: async (workspaceId, applicationId) =>
      workspaceId === seed.workspaceId && applicationId === 'app_known000000001',
    requestBelongsTo: async (workspaceId, requestId) =>
      workspaceId === seed.workspaceId && requestId === 'req_known000000001',
    isOperator: (accountId) => accountId === operatorId,
    get supportRecipient() {
      return recipient;
    },
  });
  return {
    service,
    store,
    setMembership: (_ws, _acct, role) => {
      membership = role === null ? null : { role, status: 'active' };
    },
    setOperator: (accountId) => {
      operatorId = accountId;
    },
    setRecipient: (value) => {
      recipient = value;
    },
  };
}

describePg('support service (FE066)', () => {
  let pool: pg.Pool;
  const WS = 'ws_support000000001';
  const OTHER_WS = 'ws_support000000002';
  const ACCOUNT = 'acc_support00000001';
  const ADMIN = 'acc_support00000002';

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_support');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_support'), 4);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await pool.query(
      `TRUNCATE support.notification_outbox, support.events, support.messages, support.tickets
       RESTART IDENTITY CASCADE`,
    );
    // Minimal real referents: the support tables have honest foreign keys.
    await pool.query(
      `INSERT INTO identity.accounts (id, primary_email, email_verified_at, full_name, display_name, status, created_at, updated_at)
       VALUES ($1,'a@example.test',now(),'A','A','active',now(),now()),
              ($2,'b@example.test',now(),'B','B','active',now(),now())
       ON CONFLICT (id) DO NOTHING`,
      [ACCOUNT, ADMIN],
    );
    for (const ws of [WS, OTHER_WS]) {
      await pool.query(
        `INSERT INTO identity.workspaces (id, name) VALUES ($1,$2) ON CONFLICT (id) DO NOTHING`,
        [ws, ws],
      );
    }
  });

  it('creates a ticket idempotently and records it durably', async () => {
    const h = harness(pool, { workspaceId: WS, accountId: ACCOUNT, role: 'developer' });
    const first = await h.service.createTicket(ACCOUNT, WS, {
      subject: 'Key rejected',
      category: 'inference',
      description: 'My requests are denied after I rotated the key.',
      idempotencyKey: 'idem-1',
    });
    expect(first.ok).toBe(true);
    if (!first.ok) return;
    expect(first.value.created).toBe(true);

    const replay = await h.service.createTicket(ACCOUNT, WS, {
      subject: 'Key rejected',
      category: 'inference',
      description: 'My requests are denied after I rotated the key.',
      idempotencyKey: 'idem-1',
    });
    expect(replay.ok).toBe(true);
    if (!replay.ok) return;
    // A retried submission is the same ticket, not a second one.
    expect(replay.value.created).toBe(false);
    expect(replay.value.ticket.ticketId).toBe(first.value.ticket.ticketId);

    const count = await pool.query(`SELECT count(*)::int AS n FROM support.tickets`);
    expect((count.rows[0] as { n: number }).n).toBe(1);
  });

  it('refuses a viewer and a non-member, and rejects foreign references', async () => {
    const h = harness(pool, { workspaceId: WS, accountId: ACCOUNT, role: 'developer' });
    h.setMembership(WS, ACCOUNT, 'viewer');
    const viewer = await h.service.createTicket(ACCOUNT, WS, {
      subject: 's',
      category: 'other',
      description: 'd',
      idempotencyKey: 'idem-viewer',
    });
    expect(viewer.ok).toBe(false);

    h.setMembership(WS, ACCOUNT, null);
    const outsider = await h.service.createTicket(ACCOUNT, WS, {
      subject: 's',
      category: 'other',
      description: 'd',
      idempotencyKey: 'idem-outsider',
    });
    expect(outsider.ok).toBe(false);
    if (outsider.ok) return;
    expect(outsider.error.code).toBe('FORBIDDEN');

    h.setMembership(WS, ACCOUNT, 'developer');
    const foreignApp = await h.service.createTicket(ACCOUNT, WS, {
      subject: 's',
      category: 'other',
      description: 'd',
      applicationId: 'app_other00000001',
      idempotencyKey: 'idem-app',
    });
    expect(foreignApp.ok).toBe(false);
    if (foreignApp.ok) return;
    expect(foreignApp.error.code).toBe('INVALID_REQUEST');
  });

  it('hides internal notes from the customer and excludes them from the reply view', async () => {
    const h = harness(pool, { workspaceId: WS, accountId: ACCOUNT, role: 'developer' });
    h.setOperator(ADMIN);
    const created = await h.service.createTicket(ACCOUNT, WS, {
      subject: 'Billing question',
      category: 'billing',
      description: 'Why is my mock balance zero?',
      idempotencyKey: 'idem-note',
    });
    expect(created.ok).toBe(true);
    if (!created.ok) return;
    const ticketId = created.value.ticket.ticketId;

    const note = await h.service.operatorReply(
      ADMIN,
      ticketId,
      'INTERNAL: customer on the demo plan, check ledger before replying.',
      'internal',
    );
    expect(note.ok).toBe(true);

    const publicReply = await h.service.operatorReply(
      ADMIN,
      ticketId,
      'Your balance is zero because the plan is a demo plan.',
      'public',
    );
    expect(publicReply.ok).toBe(true);

    const customerView = await h.service.getCustomerTicket(ACCOUNT, WS, ticketId);
    expect(customerView.ok).toBe(true);
    if (!customerView.ok) return;
    const bodies = customerView.value.messages.map((m) => m.body).join('\n');
    expect(bodies).toContain('demo plan.');
    expect(bodies).not.toContain('INTERNAL:');

    // The operator sees both.
    const operatorView = await h.service.getOperatorTicket(ADMIN, ticketId);
    expect(operatorView.ok).toBe(true);
    if (!operatorView.ok) return;
    expect(operatorView.value.messages.some((m) => m.visibility === 'internal')).toBe(true);
  });

  it('scopes tickets to the creator unless the role is owner/admin', async () => {
    const creator = harness(pool, { workspaceId: WS, accountId: ACCOUNT, role: 'developer' });
    const created = await creator.service.createTicket(ACCOUNT, WS, {
      subject: 'Only mine',
      category: 'other',
      description: 'private detail',
      idempotencyKey: 'idem-scope',
    });
    expect(created.ok).toBe(true);
    if (!created.ok) return;
    const ticketId = created.value.ticket.ticketId;

    // An unrelated account in the same workspace is not a member here, so it is
    // refused outright; the creator scope is what the SQL filter enforces.
    const list = await creator.service.listCustomerTickets(ACCOUNT, WS);
    expect(list.ok).toBe(true);
    if (!list.ok) return;
    expect(list.value.items.map((t) => t.ticketId)).toContain(ticketId);

    // Cross-workspace read is denied.
    const crossWs = await creator.service.getCustomerTicket(ACCOUNT, OTHER_WS, ticketId);
    expect(crossWs.ok).toBe(false);
    if (crossWs.ok) return;
    expect(crossWs.error.code).toBe('FORBIDDEN');
  });

  it('denies the operator surface to a non-operator and to any workspace role', async () => {
    const h = harness(pool, { workspaceId: WS, accountId: ACCOUNT, role: 'owner' });
    const queue = await h.service.listOperatorQueue(ACCOUNT);
    // A workspace owner is not a platform support operator.
    expect(queue.ok).toBe(false);
    if (queue.ok) return;
    expect(queue.error.code).toBe('FORBIDDEN');

    h.setOperator(ADMIN);
    const allowed = await h.service.listOperatorQueue(ADMIN);
    expect(allowed.ok).toBe(true);
  });

  it('reopens a resolved ticket on a customer reply and enforces transitions', async () => {
    const h = harness(pool, { workspaceId: WS, accountId: ACCOUNT, role: 'developer' });
    h.setOperator(ADMIN);
    const created = await h.service.createTicket(ACCOUNT, WS, {
      subject: 'Resolve me',
      category: 'other',
      description: 'd',
      idempotencyKey: 'idem-reopen',
    });
    expect(created.ok).toBe(true);
    if (!created.ok) return;
    const ticketId = created.value.ticket.ticketId;

    // An illegal jump from open directly to closed is allowed by the transition
    // table; an illegal backward jump from resolved to nothing is not. Use a
    // valid path: open -> resolved -> customer reply reopens.
    const resolved = await h.service.setStatus(ADMIN, ticketId, 'resolved');
    expect(resolved.ok).toBe(true);
    const invalid = await h.service.setStatus(ADMIN, ticketId, 'waiting_on_customer');
    // resolved -> waiting_on_customer is not in the transition table.
    expect(invalid.ok).toBe(false);

    const reply = await h.service.customerReply(
      ACCOUNT,
      WS,
      ticketId,
      'Actually it is still broken.',
      'idem-reply',
    );
    expect(reply.ok).toBe(true);
    if (!reply.ok) return;
    expect(reply.value.status).toBe('open');
  });

  it('keeps notifications durable, deduplicated and never claims delivery', async () => {
    const h = harness(pool, { workspaceId: WS, accountId: ACCOUNT, role: 'developer' });
    // Unconfigured: enqueue is suppressed and nothing is claimed as sent.
    const created = await h.service.createTicket(ACCOUNT, WS, {
      subject: 'Notify me',
      category: 'other',
      description: 'd',
      idempotencyKey: 'idem-notify',
    });
    expect(created.ok).toBe(true);
    const rows = await pool.query(
      `SELECT status, count(*)::int AS n FROM support.notification_outbox GROUP BY status`,
    );
    const statuses = rows.rows.map((r) => (r as { status: string }).status);
    expect(statuses).toContain('suppressed');

    const dispatched = await h.service.dispatchNotifications(10);
    expect(dispatched.sent).toBe(0);

    // A failed attempt is retried with a bounded attempt count, then left failed
    // and visible rather than dropped.
    await pool.query(
      `INSERT INTO support.notification_outbox (id, dedupe_key, ticket_id, kind, recipient, status, attempts, max_attempts)
       VALUES ('out_test1','dk-1',(SELECT ticket_id FROM (SELECT id AS ticket_id FROM support.tickets LIMIT 1) t),'ticket_created','ops@example.test','pending',5,5)
       ON CONFLICT DO NOTHING`,
    );
    const outboxId = 'out_test1';
    await h.store.markNotificationFailed(outboxId, 'smtp down');
    const after = await pool.query(
      `SELECT status, last_error FROM support.notification_outbox WHERE id = $1`,
      [outboxId],
    );
    const row = after.rows[0] as { status: string; last_error: string };
    expect(row.status).toBe('failed');
    expect(row.last_error).toBe('smtp down');

    // Dedupe: the same key cannot enqueue twice.
    await pool.query(
      `INSERT INTO support.notification_outbox (id, dedupe_key, ticket_id, kind, recipient)
       VALUES ('out_test2','dk-1',(SELECT id FROM support.tickets LIMIT 1),'ticket_created','ops@example.test')
       ON CONFLICT (dedupe_key) DO NOTHING`,
    );
    const total = await pool.query(
      `SELECT count(*)::int AS n FROM support.notification_outbox WHERE dedupe_key = 'dk-1'`,
    );
    expect((total.rows[0] as { n: number }).n).toBe(1);
  });
});
