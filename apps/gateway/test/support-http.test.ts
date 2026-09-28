// FE066/FE067: the support HTTP surfaces. The customer routes live on the
// console (session + CSRF); the operator inbox lives on the separate operator
// permission domain. This test proves the split end to end: a workspace owner
// can raise and read their own ticket but is refused the operator inbox, and an
// internal note never appears in a customer response body.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import Fastify from 'fastify';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createSupportStore } from '../src/modules/support/adapters/postgres.js';
import { createSupportService } from '../src/modules/support/public.js';
import { registerConsoleAuthRoutes } from '../src/http/console-auth.js';
import { registerOperatorRoutes } from '../src/http/console-operator.js';
import { databaseUrlFor, recreateDatabase } from './helpers/pg-test.js';
import type { Role } from '../src/modules/identity/public.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const WS = 'ws_supporthttp00001';
const ACCOUNT = 'acc_supporthttp0001';
const OPERATOR = 'acc_supporthttp0002';

describePg('support HTTP surfaces (FE066)', () => {
  let pool: pg.Pool;
  let app: ReturnType<typeof Fastify>;
  let membership: { role: Role; status: string } | null;
  let isOperatorId: string | null;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_supporthttp');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_supporthttp'), 4);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await pool.query(
      `TRUNCATE support.notification_outbox, support.events, support.messages, support.tickets CASCADE`,
    );
    await pool.query(
      `INSERT INTO identity.accounts (id, primary_email, email_verified_at, full_name, display_name, status)
       VALUES ($1,'owner@example.test',now(),'Owner','Owner','active'),
              ($2,'ops@example.test',now(),'Ops','Ops','active')
       ON CONFLICT (id) DO NOTHING`,
      [ACCOUNT, OPERATOR],
    );
    await pool.query(
      `INSERT INTO identity.workspaces (id, name) VALUES ($1,'Support') ON CONFLICT (id) DO NOTHING`,
      [WS],
    );
    membership = { role: 'owner', status: 'active' };
    isOperatorId = OPERATOR;

    const sessions = new Map<string, { accountId: string; csrfToken: string }>();
    sessions.set('customer-token', { accountId: ACCOUNT, csrfToken: 'csrf-customer' });
    sessions.set('operator-token', { accountId: OPERATOR, csrfToken: 'csrf-operator' });

    const identity = {
      verifySession: async (token: string | undefined) => {
        const found = token === undefined ? undefined : sessions.get(token);
        if (!found) {
          return {
            ok: false as const,
            error: { code: 'UNAUTHENTICATED' as const, message: 'no session', retryable: false },
          };
        }
        return {
          ok: true as const,
          value: {
            accountId: found.accountId,
            csrfToken: found.csrfToken,
            expiresAt: new Date(Date.now() + 60_000),
            account: {
              primaryEmail: 'x@example.test',
              emailVerified: true,
              displayName: 'X',
            },
          },
        };
      },
    };

    const support = createSupportService({
      store: createSupportStore(pool),
      getMembership: async (workspaceId, accountId) => {
        if (workspaceId !== WS || accountId !== ACCOUNT) return null;
        return membership;
      },
      isOperator: (accountId: string) => accountId === isOperatorId,
    });

    app = Fastify();
    registerConsoleAuthRoutes(app, { service: identity, cookieSecure: false, support } as never);
    registerOperatorRoutes(app, {
      identity,
      isOperator: (accountId: string) => accountId === isOperatorId,
      support,
    } as never);
  });

  async function createTicket(cookie = 'customer-token', csrf = 'csrf-customer') {
    return app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS}/support/tickets`,
      headers: {
        cookie: `heimdall_session=${cookie}`,
        'x-csrf-token': csrf,
        'idempotency-key': 'http-1',
      },
      payload: {
        subject: 'Cannot issue a key',
        category: 'account',
        description: 'The issue button says not ready.',
      },
    });
  }

  it('requires a session and CSRF for a customer submission', async () => {
    const anonymous = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS}/support/tickets`,
      payload: { subject: 's', category: 'other', description: 'd' },
    });
    expect(anonymous.statusCode).toBe(401);

    const noCsrf = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS}/support/tickets`,
      headers: { cookie: 'heimdall_session=customer-token' },
      payload: { subject: 's', category: 'other', description: 'd' },
    });
    expect(noCsrf.statusCode).toBe(403);
  });

  it('creates and reads a ticket back through the console surface', async () => {
    const created = await createTicket();
    expect(created.statusCode).toBe(201);
    const ticketId = (JSON.parse(created.body) as { ticketId: string }).ticketId;

    const read = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${WS}/support/tickets/${ticketId}`,
      headers: { cookie: 'heimdall_session=customer-token' },
    });
    expect(read.statusCode).toBe(200);
    expect(read.body).toContain('Cannot issue a key');
  });

  it('refuses the operator inbox to a workspace owner session', async () => {
    // The customer session is authenticated but not an operator.
    const queue = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/support/tickets',
      headers: { cookie: 'heimdall_session=customer-token' },
    });
    expect(queue.statusCode).toBe(403);
  });

  it('never returns an internal note in a customer response body', async () => {
    const created = await createTicket();
    const ticketId = (JSON.parse(created.body) as { ticketId: string }).ticketId;

    const note = await app.inject({
      method: 'POST',
      url: `/console/v1/operator/support/tickets/${ticketId}/messages`,
      headers: { cookie: 'heimdall_session=operator-token', 'x-csrf-token': 'csrf-operator' },
      payload: { body: 'SECRET-NOTE: escalate to founder', visibility: 'internal' },
    });
    expect(note.statusCode).toBe(201);

    const read = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${WS}/support/tickets/${ticketId}`,
      headers: { cookie: 'heimdall_session=customer-token' },
    });
    expect(read.statusCode).toBe(200);
    expect(read.body).not.toContain('SECRET-NOTE');

    // The operator does see it.
    const operatorRead = await app.inject({
      method: 'GET',
      url: `/console/v1/operator/support/tickets/${ticketId}`,
      headers: { cookie: 'heimdall_session=operator-token' },
    });
    expect(operatorRead.statusCode).toBe(200);
    expect(operatorRead.body).toContain('SECRET-NOTE');
  });
});
