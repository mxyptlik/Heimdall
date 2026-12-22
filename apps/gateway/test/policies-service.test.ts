// FE019 policy publication tests over real PostgreSQL: immutable versions,
// stale-save rejection, narrowing-only enforcement and a real read-back.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import type { PolicyRule } from '@heimdall/contracts';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createWorkspaceService } from '../src/modules/identity/application/workspaces.js';
import { createPolicyService } from '../src/modules/access/application/policies.js';
import { PLATFORM_TENANT } from '../src/modules/routing/public.js';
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

function platformRule(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'platform-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['r1'], providers: ['p1'] },
    classifierEgress: { regions: ['r1'], providers: ['p1'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

describePg('policy service', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let bobId: string;
  let workspaceId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_policies');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_policies'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const accounts = createIdentityStore(pool);
    aliceId = (await accounts.upsertAccountFromIdentity(ALICE, Date.now())).accountId;
    bobId = (await accounts.upsertAccountFromIdentity(BOB, Date.now())).accountId;
    const access = createAccessStore(pool);
    const published = await access.publishPolicy(
      PLATFORM_TENANT as never,
      'pol_platform0001' as never,
      platformRule(),
      true,
    );
    if (!published.ok) throw new Error('platform policy publish failed');
    const workspaces = createWorkspaceService({
      store: createWorkspaceStore(pool),
      getAccount: (id) => accounts.getAccount(id),
    });
    const boot = await workspaces.bootstrap(aliceId, 'Alice Labs');
    if (!boot.ok) throw new Error('bootstrap failed');
    workspaceId = boot.value.workspaceId;
  });

  function service() {
    const access = createAccessStore(pool);
    const workspaceStore = createWorkspaceStore(pool);
    return createPolicyService({
      store: {
        getPolicy: (tenantId, version) => access.getPolicy(tenantId, version),
        latestPolicyVersion: (tenantId) => access.latestPolicyVersion(tenantId),
        listPolicyVersions: (tenantId) => access.listPolicyVersions(tenantId),
        insertPolicyVersion: (tenantId, version, rule) =>
          access.insertPolicyVersion(tenantId, version, rule),
      },
      getMembership: (ws, account) => workspaceStore.getMembership(ws, account),
    });
  }

  it('publishes a narrowing policy, reads it back, and lists it as active', async () => {
    const policies = service();
    const rule: PolicyRule = { ...platformRule(), latency: { maxP99Ms: 20000 } };
    const published = await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'tenant-v1',
      rule,
    });
    expect(published.ok).toBe(true);
    const readBack = await policies.get(aliceId, workspaceId, 'tenant-v1');
    expect(readBack.ok).toBe(true);
    if (readBack.ok) expect(readBack.value.active).toBe(true);
    const list = await policies.list(aliceId, workspaceId);
    expect(list.ok && list.value.length === 1).toBe(true);
    if (list.ok) expect(list.value[0]?.active).toBe(true);
  });

  it('refuses a widening rule and reports it specifically', async () => {
    const policies = service();
    const widen: PolicyRule = { ...platformRule(), latency: { maxP99Ms: 60000 } };
    const result = await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'widen',
      rule: widen,
    });
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('POLICY_WIDENING_DENIED');
    // Nothing was written.
    const list = await policies.list(aliceId, workspaceId);
    expect(list.ok && list.value.length === 0).toBe(true);
  });

  it('refuses a stale concurrent save and a duplicate immutable version', async () => {
    const policies = service();
    const first = await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'v1',
      rule: { ...platformRule(), latency: { maxP99Ms: 20000 } },
    });
    expect(first.ok).toBe(true);

    // A client that loaded no active version now saves against a changed active.
    const stale = await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'v2',
      rule: { ...platformRule(), latency: { maxP99Ms: 15000 } },
      expectedActiveVersion: null,
    });
    expect(stale.ok).toBe(false);
    if (!stale.ok) expect(stale.error.code).toBe('STALE_REVISION');

    const fresh = await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'v2',
      rule: { ...platformRule(), latency: { maxP99Ms: 15000 } },
      expectedActiveVersion: 'v1',
    });
    expect(fresh.ok).toBe(true);

    const duplicate = await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'v1',
      rule: { ...platformRule(), latency: { maxP99Ms: 10000 } },
    });
    expect(duplicate.ok).toBe(false);
    if (!duplicate.ok) expect(duplicate.error.code).toBe('CONFLICT');
  });

  it('denies a non-member and a viewer publish', async () => {
    const policies = service();
    const foreign = await policies.publish({
      actorAccountId: bobId,
      workspaceId,
      version: 'v1',
      rule: { ...platformRule(), latency: { maxP99Ms: 20000 } },
    });
    expect(foreign.ok).toBe(false);
    if (!foreign.ok) expect(foreign.error.code).toBe('FORBIDDEN');

    await createWorkspaceStore(pool).upsertActiveMembership(
      workspaceId,
      bobId,
      'viewer',
      Date.now(),
    );
    const viewerPublish = await policies.publish({
      actorAccountId: bobId,
      workspaceId,
      version: 'v2',
      rule: { ...platformRule(), latency: { maxP99Ms: 20000 } },
    });
    expect(viewerPublish.ok).toBe(false);
    if (!viewerPublish.ok) expect(viewerPublish.error.code).toBe('FORBIDDEN');
  });

  it('diffs two immutable versions by field', async () => {
    const policies = service();
    await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'v1',
      rule: { ...platformRule(), latency: { maxP99Ms: 20000 } },
    });
    await policies.publish({
      actorAccountId: aliceId,
      workspaceId,
      version: 'v2',
      rule: { ...platformRule(), latency: { maxP99Ms: 15000 }, riskMinimum: 'high' },
    });
    const diff = await policies.diff(aliceId, workspaceId, 'v1', 'v2');
    expect(diff.ok).toBe(true);
    if (!diff.ok) return;
    const paths = diff.value.map((e) => e.path);
    expect(paths).toContain('latency.maxP99Ms');
    expect(paths).toContain('riskMinimum');
  });
});
