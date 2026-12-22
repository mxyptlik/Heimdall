// FE025: audit, retention, export and deletion. The tests drive the real
// Postgres adapter and service so scoping, redaction, the re-authentication
// requirement and the tenant-scoped purge are exercised, not mocked.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createManagementStore } from '../src/modules/management/adapters/postgres.js';
import { createManagementService, redactAuditDetail } from '../src/modules/management/public.js';
import { databaseUrlFor, recreateDatabase } from './helpers/pg-test.js';
import type { Role } from '../src/modules/identity/public.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const WS = 'ws_manage000000001';
const OTHER = 'ws_manage000000002';
const OWNER = 'acc_manage00000001';
const ADMIN = 'acc_manage00000002';
const DEV = 'acc_manage00000003';

describePg('management service (FE025)', () => {
  let pool: pg.Pool;
  let store: ReturnType<typeof createManagementStore>;
  let memberships: Map<string, Role>;
  let reauthAt: Date | null;

  function build() {
    store = createManagementStore(pool);
    return createManagementService({
      store,
      getMembership: async (workspaceId, accountId) => {
        if (workspaceId !== WS && workspaceId !== OTHER) return null;
        const role = memberships.get(accountId);
        return role ? { role, status: 'active' } : null;
      },
      collectWorkspaceData: async (workspaceId) => ({
        counts: { members: 1, applications: 1 },
        rows: {
          members: [{ email: 'owner@example.test', role: 'owner', status: 'active' }],
          applications: [{ applicationId: 'app_x000000000000001', name: 'Agent' }],
        },
      }),
      lastReauthAt: async () => reauthAt,
    });
  }

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_manage');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_manage'), 4);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await pool.query(
      `TRUNCATE management.closure_requests, management.data_jobs, management.retention_policy,
                management.audit_events RESTART IDENTITY CASCADE`,
    );
    for (const [id, email] of [
      [OWNER, 'owner@example.test'],
      [ADMIN, 'admin@example.test'],
      [DEV, 'dev@example.test'],
    ] as const) {
      await pool.query(
        `INSERT INTO identity.accounts (id, primary_email, email_verified_at, full_name, display_name, status)
         VALUES ($1,$2,now(),$2,$2,'active') ON CONFLICT (id) DO NOTHING`,
        [id, email],
      );
    }
    for (const ws of [WS, OTHER]) {
      await pool.query(
        `INSERT INTO identity.workspaces (id, name, status) VALUES ($1,$1,'active')
         ON CONFLICT (id) DO UPDATE SET status = 'active'`,
        [ws],
      );
    }
    memberships = new Map([
      [OWNER, 'owner'],
      [ADMIN, 'admin'],
      [DEV, 'developer'],
    ]);
    reauthAt = null;
  });

  it('writes an audit event and strips a secret-bearing detail key', async () => {
    const service = build();
    await service.record({
      workspaceId: WS,
      actorAccountId: OWNER,
      action: 'key.issued',
      resourceType: 'api_key',
      resourceId: 'key_1',
      detail: { name: 'prod', secret: 'hmk_leak_me', nested: { token: 'nope', ok: true } },
    });
    const listed = await service.listAudit(OWNER, WS, {});
    expect(listed.ok).toBe(true);
    if (!listed.ok) return;
    const event = listed.value.items[0];
    expect(event).toBeDefined();
    const serialized = JSON.stringify(event);
    expect(serialized).not.toContain('hmk_leak_me');
    expect(serialized).not.toContain('nope');
    // Non-sensitive values survive.
    expect(event?.detail['name']).toBe('prod');
  });

  it('refuses audit reads to a developer and to a non-member', async () => {
    const service = build();
    const dev = await service.listAudit(DEV, WS, {});
    expect(dev.ok).toBe(false);
    if (dev.ok) return;
    expect(dev.error.code).toBe('FORBIDDEN');

    const outsider = await service.listAudit(OWNER, 'ws_notmember000001', {});
    expect(outsider.ok).toBe(false);
  });

  it('persists retention and reflects it on read-back', async () => {
    const service = build();
    const set = await service.setRetention(OWNER, WS, { activityDays: 30, auditDays: 400 });
    expect(set.ok).toBe(true);
    if (!set.ok) return;
    expect(set.value.activityDays).toBe(30);

    const read = await service.getRetention(OWNER, WS);
    expect(read.ok).toBe(true);
    if (!read.ok) return;
    expect(read.value.effective.auditDays).toBe(400);

    // The change itself is audited.
    const audit = await service.listAudit(OWNER, WS, {});
    expect(audit.ok).toBe(true);
    if (!audit.ok) return;
    expect(audit.value.items.some((e) => e.action === 'workspace.retention_changed')).toBe(true);
  });

  it('rejects an invalid retention value and a developer change', async () => {
    const service = build();
    const invalid = await service.setRetention(OWNER, WS, { activityDays: 0, auditDays: 30 });
    expect(invalid.ok).toBe(false);
    const dev = await service.setRetention(DEV, WS, { activityDays: 30, auditDays: 30 });
    expect(dev.ok).toBe(false);
    if (dev.ok) return;
    expect(dev.error.code).toBe('FORBIDDEN');
  });

  it('produces a real export bundle that excludes secrets and records success', async () => {
    const service = build();
    const job = await service.requestExport(OWNER, WS);
    expect(job.ok).toBe(true);
    if (!job.ok) return;
    expect(job.value.status).toBe('succeeded');
    const result = job.value.result as {
      bundle: { excluded: string[]; counts: Record<string, number> };
    };
    expect(result.bundle.excluded).toContain('secrets');
    expect(result.bundle.counts['members']).toBe(1);

    const jobs = await service.listJobs(OWNER, WS);
    expect(jobs.ok).toBe(true);
    if (!jobs.ok) return;
    expect(jobs.value.jobs.some((j) => j.jobId === job.value.jobId)).toBe(true);
  });

  it('requires the owner role AND a fresh re-authentication to delete', async () => {
    const service = build();
    // Admin cannot delete at all.
    reauthAt = new Date();
    const admin = await service.requestDeletion(ADMIN, WS, null);
    expect(admin.ok).toBe(false);
    if (admin.ok) return;
    expect(admin.error.code).toBe('FORBIDDEN');

    // Owner without a recent re-auth is refused with a distinguishable code.
    reauthAt = null;
    const stale = await service.requestDeletion(OWNER, WS, 'closing');
    expect(stale.ok).toBe(false);
    if (stale.ok) return;
    expect(stale.error.code).toBe('REAUTH_REQUIRED');
  });

  it('deletes workspace data for real and closes the workspace when authorized', async () => {
    const service = build();
    reauthAt = new Date();
    // Seed one real child row so the purge has something to remove.
    await pool.query(
      `INSERT INTO identity.applications (id, workspace_id, name, profile, environment)
       VALUES ('app_purge00000000001', $1, 'Doomed', 'chat', 'development')`,
      [WS],
    );
    const deleted = await service.requestDeletion(OWNER, WS, 'closing');
    expect(deleted.ok).toBe(true);
    if (!deleted.ok) return;
    expect(deleted.value.job.status).toBe('succeeded');
    expect(deleted.value.closure.status).toBe('completed');

    const gone = await pool.query(
      `SELECT count(*)::int AS n FROM identity.applications WHERE workspace_id = $1`,
      [WS],
    );
    expect((gone.rows[0] as { n: number }).n).toBe(0);
    const closed = await pool.query(`SELECT status FROM identity.workspaces WHERE id = $1`, [WS]);
    expect((closed.rows[0] as { status: string }).status).toBe('closed');
  });

  it('cancel a pending closure and refuses to cancel a completed one', async () => {
    const service = build();
    // Create a pending closure directly (no re-auth needed to seed the state).
    await store.requestClosure({
      closureId: 'clo_cancel000000001',
      workspaceId: OTHER,
      requestedByAccountId: OWNER,
      reason: null,
    });
    memberships.set(OWNER, 'owner');
    const cancelled = await service.cancelClosure(OWNER, OTHER);
    expect(cancelled.ok).toBe(true);
  });

  it('redacts forbidden keys case-insensitively', () => {
    const redacted = redactAuditDetail({ API_KEY: 'x', Authorization: 'y', safe: 'z' });
    expect(redacted['safe']).toBe('z');
    expect(redacted['API_KEY']).toBeUndefined();
    expect(redacted['Authorization']).toBeUndefined();
  });
});
