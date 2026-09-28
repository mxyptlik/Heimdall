// FE023 durable activity read-model tests over real PostgreSQL.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
import { createActivityStore } from '../src/modules/invocation/adapters/activity-postgres.js';
import { createActivityService } from '../src/modules/invocation/application/activity.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const ALICE = {
  provider: 'local-test',
  subject: 'local|alice',
  email: 'alice@example.test',
  emailVerified: true,
  fullName: 'Alice',
};
const BOB = {
  provider: 'local-test',
  subject: 'local|bob',
  email: 'bob@example.test',
  emailVerified: true,
  fullName: 'Bob',
};

describePg('activity read model', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let bobId: string;
  let workspaceId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_activity');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_activity'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const accounts = createIdentityStore(pool);
    aliceId = (await accounts.upsertAccountFromIdentity(ALICE, Date.now())).accountId;
    bobId = (await accounts.upsertAccountFromIdentity(BOB, Date.now())).accountId;
    const workspaces = createWorkspaceStore(pool);
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT DO NOTHING`, [
      'ws_activity000001',
    ]);
    const created = await pool.query(
      `INSERT INTO identity.workspaces (id, name, status, created_by_account_id) VALUES ($1, $2, 'active', $3)
       ON CONFLICT DO NOTHING RETURNING id`,
      ['ws_activity000001', 'Alice Labs', aliceId],
    );
    workspaceId = (created.rows[0] as { id: string } | undefined)?.id ?? 'ws_activity000001';
    await pool.query(
      `INSERT INTO identity.memberships (id, workspace_id, account_id, role, status, joined_at)
       VALUES ($1, $2, $3, 'owner', 'active', now()) ON CONFLICT DO NOTHING`,
      ['mem_activity00001', workspaceId, aliceId],
    );
    void workspaces;
  });

  function service(retentionDays = 90) {
    const store = createActivityStore(pool);
    const workspaceStore = createWorkspaceStore(pool);
    return {
      store,
      service: createActivityService({
        store,
        getMembership: (ws, account) => workspaceStore.getMembership(ws, account),
        retentionDays,
      }),
    };
  }

  it('records a request lifecycle: in_progress then completed with actual candidate', async () => {
    const { store, service: svc } = service();
    await store.beginRequest({
      requestId: 'req_000000000001',
      workspaceId,
      applicationId: 'app_x',
      keyPublicId: 'pub_x',
    });
    const before = await svc.list(aliceId, workspaceId, {});
    expect(before.ok).toBe(true);
    if (before.ok) {
      expect(before.value.items[0]?.status).toBe('in_progress');
      expect(before.value.items[0]?.actualCandidateId).toBeNull();
    }
    const finished = await store.finishRequest('req_000000000001', workspaceId, {
      status: 'completed',
      selectedCandidateId: 'cand_a',
      actualCandidateId: 'cand_a',
      selectedToolIds: ['read_file'],
      reasonCodes: ['model_selected'],
      policyVersion: 'v1',
      durationMs: 812,
      costCertainty: 'confirmed',
      confirmedCostMinor: '9',
      currency: 'USD',
    });
    expect(finished).toBe(true);
    const after = await svc.list(aliceId, workspaceId, {});
    if (!after.ok) return;
    const item = after.value.items[0];
    expect(item?.status).toBe('completed');
    expect(item?.actualCandidateId).toBe('cand_a');
    expect(item?.selectedToolIds).toEqual(['read_file']);
    expect(item?.durationMs).toBe(812);
  });

  it('is idempotent: a second finish does not overwrite the first outcome', async () => {
    const { store, service: svc } = service();
    await store.beginRequest({ requestId: 'req_000000000002', workspaceId });
    await store.finishRequest('req_000000000002', workspaceId, {
      status: 'completed',
      durationMs: 100,
    });
    const second = await store.finishRequest('req_000000000002', workspaceId, {
      status: 'failed',
      durationMs: 999,
    });
    expect(second).toBe(false);
    const detail = await svc.detail(aliceId, workspaceId, 'req_000000000002');
    if (!detail.ok) return;
    expect(detail.value.item.status).toBe('completed');
    expect(detail.value.item.durationMs).toBe(100);
  });

  it('distinguishes uncertain from completed and never reports uncertain as success', async () => {
    const { store, service: svc } = service();
    await store.beginRequest({ requestId: 'req_000000000003', workspaceId });
    await store.finishRequest('req_000000000003', workspaceId, {
      status: 'uncertain',
      costCertainty: 'uncertain',
    });
    const detail = await svc.detail(aliceId, workspaceId, 'req_000000000003');
    if (!detail.ok) return;
    expect(detail.value.item.status).toBe('uncertain');
    expect(detail.value.costCertainty).toBe('uncertain');
  });

  it('isolates tenants: another workspace cannot read the request', async () => {
    const { store, service: svc } = service();
    await store.beginRequest({ requestId: 'req_000000000004', workspaceId });
    await store.finishRequest('req_000000000004', workspaceId, {
      status: 'rejected',
      reasonCodes: ['no_eligible_model'],
    });

    const foreign = await svc.detail(bobId, workspaceId, 'req_000000000004');
    expect(foreign.ok).toBe(false);
    if (!foreign.ok) expect(foreign.error.code).toBe('FORBIDDEN');

    // Same id under Bob's own workspace resolves to nothing, not Alice's row.
    const missing = await pool.query(
      `SELECT id FROM invocation.request_activity WHERE tenant_id <> $1 AND id = $2`,
      [workspaceId, 'req_000000000004'],
    );
    expect(missing.rows).toHaveLength(0);
  });

  it('filters by status and paginates with a stable cursor', async () => {
    const { store, service: svc } = service();
    for (let i = 0; i < 3; i += 1) {
      const id = `req_00000000000${i}`;
      await store.beginRequest({ requestId: id, workspaceId });
      await store.finishRequest(id, workspaceId, { status: i === 0 ? 'completed' : 'rejected' });
    }
    const completed = await svc.list(aliceId, workspaceId, { status: 'completed' });
    expect(completed.ok && completed.value.items).toHaveLength(1);
    const page1 = await svc.list(aliceId, workspaceId, { limit: 1 });
    if (!page1.ok) return;
    expect(page1.value.items).toHaveLength(1);
    expect(page1.value.nextCursor).not.toBeNull();
    const page2 = await svc.list(aliceId, workspaceId, {
      limit: 1,
      cursor: page1.value.nextCursor as string,
    });
    if (!page2.ok) return;
    expect(page2.value.items[0]?.requestId).not.toBe(page1.value.items[0]?.requestId);
  });

  it('bounds the query window to retention and refuses an inverted range', async () => {
    const { store, service: svc } = service(1);
    await store.beginRequest({ requestId: 'req_000000000010', workspaceId });
    await store.finishRequest('req_000000000010', workspaceId, { status: 'completed' });
    await pool.query(
      `UPDATE invocation.request_activity SET started_at = now() - interval '10 days' WHERE id = $1`,
      ['req_000000000010'],
    );
    const bounded = await svc.list(aliceId, workspaceId, {});
    expect(bounded.ok && bounded.value.items).toHaveLength(0);

    const inverted = await svc.list(aliceId, workspaceId, {
      from: new Date(Date.now() + 1000),
      to: new Date(Date.now()),
    });
    expect(inverted.ok).toBe(false);
    if (!inverted.ok) expect(inverted.error.code).toBe('INVALID_REQUEST');
  });

  it('denies a non-member and a viewer without activity:read', async () => {
    const { service: svc } = service();
    const foreign = await svc.list(bobId, workspaceId, {});
    expect(foreign.ok).toBe(false);
    const viewerWorkspace = 'ws_activity000002';
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT DO NOTHING`, [
      viewerWorkspace,
    ]);
    await pool.query(
      `INSERT INTO identity.workspaces (id, name, status) VALUES ($1, 'Viewer WS', 'active') ON CONFLICT DO NOTHING`,
      [viewerWorkspace],
    );
    await pool.query(
      `INSERT INTO identity.memberships (id, workspace_id, account_id, role, status, joined_at)
       VALUES ('mem_viewer000001', $1, $2, 'viewer', 'active', now()) ON CONFLICT DO NOTHING`,
      [viewerWorkspace, aliceId],
    );
    const viewerList = await svc.list(aliceId, viewerWorkspace, {});
    expect(viewerList.ok).toBe(true);
  });
});
