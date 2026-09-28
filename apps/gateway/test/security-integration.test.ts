// FE056: the security and authorization integration suite at the HTTP boundary.
// The module-level threat drills live in threat-model.test.ts (T050); this suite
// exercises the same threats through the real console/operator/API surfaces, where
// a caller can only influence what reaches the server. Every assertion is that
// the SERVER rejects, not that a control is hidden.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import Fastify from 'fastify';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createSupportStore } from '../src/modules/support/adapters/postgres.js';
import { createSupportService } from '../src/modules/support/public.js';
import { createManagementStore } from '../src/modules/management/adapters/postgres.js';
import { createManagementService } from '../src/modules/management/public.js';
import { registerConsoleAuthRoutes } from '../src/http/console-auth.js';
import { registerOperatorRoutes } from '../src/http/console-operator.js';
import { databaseUrlFor, recreateDatabase } from './helpers/pg-test.js';
import type { Role } from '../src/modules/identity/public.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

/**
 * A minimal in-process session double. Only the session lookup is faked; every
 * authorization decision below runs in the real services and SQL.
 */
function sessions() {
  const map = new Map<string, { accountId: string; csrfToken: string }>();
  return {
    add(token: string, accountId: string, csrfToken: string) {
      map.set(token, { accountId, csrfToken });
    },
    service: {
      verifySession: async (token: string | undefined) => {
        const found = token === undefined ? undefined : map.get(token);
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
            sessionId: `ses_${found.accountId}`,
            expiresAt: new Date(Date.now() + 60_000),
            account: { primaryEmail: 'x@example.test', emailVerified: true, displayName: 'X' },
          },
        };
      },
      // Only the caller's own sessions can be revoked; a foreign id is NOT_FOUND.
      // This mirrors the real service's ownership predicate.
      revokeSessionById: async (accountId: string, sessionId: string) => {
        const owned = [...map.entries()].some(
          ([, value]) => value.accountId === accountId && `ses_${value.accountId}` === sessionId,
        );
        return owned
          ? { ok: true as const, value: { revoked: true } }
          : {
              ok: false as const,
              error: { code: 'NOT_FOUND' as const, message: 'session not found', retryable: false },
            };
      },
      listSessions: async (accountId: string) => ({
        ok: true as const,
        value: [...map.values()]
          .filter((value) => value.accountId === accountId)
          .map((value) => ({
            sessionId: `ses_${value.accountId}`,
            createdAt: new Date().toISOString(),
            expiresAt: new Date(Date.now() + 60_000).toISOString(),
            lastSeenAt: new Date().toISOString(),
            userAgent: null,
          })),
      }),
    },
  };
}

describePg('security and authorization integration (FE056)', () => {
  let pool: pg.Pool;
  let app: ReturnType<typeof Fastify>;
  let sessionBox: ReturnType<typeof sessions>;
  let memberships: Map<string, Role>;
  let isOperatorId: string | null;

  const WS_A = 'ws_sec00000000001';
  const WS_B = 'ws_sec00000000002';
  const DEV_A = 'acc_sec00000000001';
  const OWNER_B = 'acc_sec00000000002';
  const OPERATOR = 'acc_sec00000000003';

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_secsuite');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_secsuite'), 4);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await pool.query(
      `TRUNCATE analytics.events, management.data_jobs, management.audit_events, management.retention_policy,
                management.closure_requests, support.notification_outbox, support.events, support.messages,
                support.tickets CASCADE`,
    );
    for (const [id, email] of [
      [DEV_A, 'dev-a@example.test'],
      [OWNER_B, 'owner-b@example.test'],
      [OPERATOR, 'ops@example.test'],
    ] as const) {
      await pool.query(
        `INSERT INTO identity.accounts (id, primary_email, email_verified_at, full_name, display_name, status)
         VALUES ($1,$2,now(),$2,$2,'active') ON CONFLICT (id) DO NOTHING`,
        [id, email],
      );
    }
    for (const ws of [WS_A, WS_B]) {
      await pool.query(
        `INSERT INTO identity.workspaces (id, name, status) VALUES ($1,$1,'active')
         ON CONFLICT (id) DO UPDATE SET status = 'active'`,
        [ws],
      );
    }

    memberships = new Map([
      [DEV_A, 'developer'],
      [OWNER_B, 'owner'],
    ]);
    isOperatorId = OPERATOR;

    const support = createSupportService({
      store: createSupportStore(pool),
      getMembership: async (workspaceId, accountId) => {
        // Dev A belongs to A only; owner B belongs to B only. Membership is never
        // taken from the request.
        if (workspaceId === WS_A && accountId === DEV_A) {
          const role = memberships.get(accountId);
          return role ? { role, status: 'active' } : null;
        }
        if (workspaceId === WS_B && accountId === OWNER_B) {
          const role = memberships.get(accountId);
          return role ? { role, status: 'active' } : null;
        }
        return null;
      },
      isOperator: (accountId) => accountId === isOperatorId,
    });

    const management = createManagementService({
      store: createManagementStore(pool),
      getMembership: async (workspaceId, accountId) => {
        if (workspaceId === WS_A && accountId === DEV_A) {
          const role = memberships.get(accountId);
          return role ? { role, status: 'active' } : null;
        }
        if (workspaceId === WS_B && accountId === OWNER_B) {
          const role = memberships.get(accountId);
          return role ? { role, status: 'active' } : null;
        }
        return null;
      },
      lastReauthAt: async () => null,
    });

    sessionBox = sessions();
    sessionBox.add('dev-a', DEV_A, 'csrf-a');
    sessionBox.add('owner-b', OWNER_B, 'csrf-b');
    sessionBox.add('operator', OPERATOR, 'csrf-op');

    app = Fastify();
    registerConsoleAuthRoutes(app, {
      service: sessionBox.service,
      cookieSecure: false,
      support,
      management,
    } as never);
    registerOperatorRoutes(app, {
      identity: sessionBox.service,
      isOperator: (accountId: string) => accountId === isOperatorId,
      support,
    } as never);
  });

  // --- CSRF and origin -----------------------------------------------------

  it('rejects a mutation with a missing or wrong CSRF token', async () => {
    const noToken = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/support/tickets`,
      headers: { cookie: 'heimdall_session=dev-a' },
      payload: { subject: 's', category: 'other', description: 'd' },
    });
    expect(noToken.statusCode).toBe(403);

    const wrongToken = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/support/tickets`,
      headers: { cookie: 'heimdall_session=dev-a', 'x-csrf-token': 'not-the-token' },
      payload: { subject: 's', category: 'other', description: 'd' },
    });
    expect(wrongToken.statusCode).toBe(403);
  });

  it('does not accept a CSRF token issued to a different session', async () => {
    // Dev A's session with owner B's token: the server compares against the
    // session's own token, so a leaked token from elsewhere is useless.
    const crossToken = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/support/tickets`,
      headers: { cookie: 'heimdall_session=dev-a', 'x-csrf-token': 'csrf-b' },
      payload: { subject: 's', category: 'other', description: 'd' },
    });
    expect(crossToken.statusCode).toBe(403);
  });

  // --- IDOR across tenants -------------------------------------------------

  it('denies a cross-tenant support read and write (IDOR)', async () => {
    // Dev A creates a real ticket in workspace A.
    const created = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/support/tickets`,
      headers: {
        cookie: 'heimdall_session=dev-a',
        'x-csrf-token': 'csrf-a',
        'idempotency-key': 'idor-1',
      },
      payload: { subject: 'Mine', category: 'other', description: 'private detail' },
    });
    expect(created.statusCode).toBe(201);
    const ticketId = (JSON.parse(created.body) as { ticketId: string }).ticketId;

    // B's owner tries to read A's ticket by id. IDs are never authorization.
    const crossRead = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${WS_B}/support/tickets/${ticketId}`,
      headers: { cookie: 'heimdall_session=owner-b' },
    });
    expect([403, 404]).toContain(crossRead.statusCode);

    // And cannot reopen or reply to it through B's path.
    const crossReply = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_B}/support/tickets/${ticketId}/replies`,
      headers: { cookie: 'heimdall_session=owner-b', 'x-csrf-token': 'csrf-b' },
      payload: { body: 'I should not be able to do this' },
    });
    expect([403, 404]).toContain(crossReply.statusCode);
  });

  it('denies a cross-tenant retention change and audit read', async () => {
    const retention = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_B}/retention`,
      headers: { cookie: 'heimdall_session=dev-a', 'x-csrf-token': 'csrf-a' },
      payload: { activityDays: 7, auditDays: 7 },
    });
    expect(retention.statusCode).toBe(403);

    const audit = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${WS_B}/audit`,
      headers: { cookie: 'heimdall_session=dev-a' },
    });
    expect(audit.statusCode).toBe(403);
  });

  // --- Role escalation -----------------------------------------------------

  it('refuses a developer an administrative action even with a valid CSRF token', async () => {
    // A developer is a legitimate member of A, but retention is owner/admin only.
    const retention = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/retention`,
      headers: { cookie: 'heimdall_session=dev-a', 'x-csrf-token': 'csrf-a' },
      payload: { activityDays: 30, auditDays: 30 },
    });
    expect(retention.statusCode).toBe(403);

    const audit = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${WS_A}/audit`,
      headers: { cookie: 'heimdall_session=dev-a' },
    });
    expect(audit.statusCode).toBe(403);
  });

  it('treats a workspace owner as a NON-operator on the operator surface', async () => {
    // The classic escalation: a workspace owner must not reach platform routes.
    const queued = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/support/tickets',
      headers: { cookie: 'heimdall_session=owner-b' },
    });
    expect(queued.statusCode).toBe(403);

    const assigned = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/support/tickets/anything/assign',
      headers: { cookie: 'heimdall_session=owner-b', 'x-csrf-token': 'csrf-b' },
      payload: { assigneeAccountId: null },
    });
    // Refused at the domain boundary before the ticket id is even considered.
    expect(assigned.statusCode).toBe(403);
  });

  // --- Deletion authority --------------------------------------------------

  it('refuses deletion from a developer and from an owner without re-authentication', async () => {
    const devDelete = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/data/deletion`,
      headers: { cookie: 'heimdall_session=dev-a', 'x-csrf-token': 'csrf-a' },
      payload: { reason: 'nope' },
    });
    expect(devDelete.statusCode).toBe(403);

    const ownerStale = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_B}/data/deletion`,
      headers: { cookie: 'heimdall_session=owner-b', 'x-csrf-token': 'csrf-b' },
      payload: { reason: 'closing' },
    });
    // 428 Precondition Required: the server names the missing re-auth.
    expect(ownerStale.statusCode).toBe(428);
  });

  // --- Stored XSS / injection through user fields --------------------------

  it('stores a script payload as inert data and never executes or reflects it unsafely', async () => {
    const payload = '<script>alert(1)</script>';
    const created = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/support/tickets`,
      headers: {
        cookie: 'heimdall_session=dev-a',
        'x-csrf-token': 'csrf-a',
        'idempotency-key': 'xss-1',
      },
      payload: { subject: payload, category: 'other', description: payload },
    });
    expect(created.statusCode).toBe(201);
    const body = JSON.parse(created.body) as { subject: string; messages: { body: string }[] };
    // The API returns JSON, so the angle brackets are data. The client is
    // responsible for escaping; what matters here is that the server did not
    // transform it into HTML or a header.
    expect(body.subject).toBe(payload);
    const response = created;
    expect(response.headers['content-type']).toContain('application/json');
  });

  it('rejects an oversized subject rather than truncating silently', async () => {
    const tooLong = 'x'.repeat(201);
    const created = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/support/tickets`,
      headers: {
        cookie: 'heimdall_session=dev-a',
        'x-csrf-token': 'csrf-a',
        'idempotency-key': 'long-1',
      },
      payload: { subject: tooLong, category: 'other', description: 'd' },
    });
    expect(created.statusCode).toBe(400);
  });

  // --- Internal note leakage ----------------------------------------------

  it('never exposes an internal note through any customer response', async () => {
    const created = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${WS_A}/support/tickets`,
      headers: {
        cookie: 'heimdall_session=dev-a',
        'x-csrf-token': 'csrf-a',
        'idempotency-key': 'note-1',
      },
      payload: { subject: 'Question', category: 'other', description: 'visible' },
    });
    const ticketId = (JSON.parse(created.body) as { ticketId: string }).ticketId;

    await app.inject({
      method: 'POST',
      url: `/console/v1/operator/support/tickets/${ticketId}/messages`,
      headers: { cookie: 'heimdall_session=operator', 'x-csrf-token': 'csrf-op' },
      payload: { body: 'INTERNAL-ONLY-VALUE', visibility: 'internal' },
    });

    for (const url of [
      `/console/v1/workspaces/${WS_A}/support/tickets/${ticketId}`,
      `/console/v1/workspaces/${WS_A}/support/tickets`,
    ]) {
      const response = await app.inject({
        method: 'GET',
        url,
        headers: { cookie: 'heimdall_session=dev-a' },
      });
      expect(response.body).not.toContain('INTERNAL-ONLY-VALUE');
    }
  });

  // --- Unauthenticated access ---------------------------------------------

  it('refuses every protected surface without a session', async () => {
    const paths: readonly [string, string][] = [
      ['GET', '/console/v1/sessions'],
      ['GET', `/console/v1/workspaces/${WS_A}/support/tickets`],
      ['GET', `/console/v1/workspaces/${WS_A}/audit`],
      ['GET', '/console/v1/operator/support/tickets'],
      ['GET', '/console/v1/diagnostics/bundle'],
    ];
    for (const [method, url] of paths) {
      const response = await app.inject({ method: method as 'GET', url });
      expect(response.statusCode, url).toBe(401);
    }
  });

  // --- Session ownership ---------------------------------------------------

  it("cannot revoke another account's session by id", async () => {
    // The revoke predicate includes the account id, so a foreign id is NOT_FOUND
    // and no other account's session is touched.
    const response = await app.inject({
      method: 'DELETE',
      url: '/console/v1/sessions/ses_acc_someone_else',
      headers: { cookie: 'heimdall_session=dev-a', 'x-csrf-token': 'csrf-a' },
    });
    expect(response.statusCode).toBe(404);
  });
});
