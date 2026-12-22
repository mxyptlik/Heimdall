// FE018 API-key lifecycle tests over real PostgreSQL.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
import { createApplicationStore } from '../src/modules/identity/adapters/applications-postgres.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createWorkspaceService } from '../src/modules/identity/application/workspaces.js';
import { createApplicationService } from '../src/modules/identity/application/applications.js';
import { createKeyService } from '../src/modules/identity/application/keys.js';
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

describePg('key lifecycle service', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let bobId: string;
  let workspaceId: string;
  let applicationId: string;
  let bobWorkspaceId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_keys');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_keys'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const accounts = createIdentityStore(pool);
    aliceId = (await accounts.upsertAccountFromIdentity(ALICE, Date.now())).accountId;
    bobId = (await accounts.upsertAccountFromIdentity(BOB, Date.now())).accountId;
    const workspaces = createWorkspaceService({
      store: createWorkspaceStore(pool),
      getAccount: (id) => accounts.getAccount(id),
    });
    const alice = await workspaces.bootstrap(aliceId, 'Alice Labs');
    const bob = await workspaces.bootstrap(bobId, 'Bob Labs');
    if (!alice.ok || !bob.ok) throw new Error('bootstrap failed');
    workspaceId = alice.value.workspaceId;
    bobWorkspaceId = bob.value.workspaceId;
    const applications = createApplicationService({
      store: createApplicationStore(pool),
      getMembership: (ws, account) => createWorkspaceStore(pool).getMembership(ws, account),
    });
    const app = await applications.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'Coding Agent',
      profile: 'coding-agent',
      environment: 'development',
    });
    if (!app.ok) throw new Error('application create failed');
    applicationId = app.value.applicationId;
  });

  function harness(nowMs = 1_800_000_000_000) {
    const workspaceStore = createWorkspaceStore(pool);
    const applicationStore = createApplicationStore(pool);
    const access = createAccessStore(pool);
    let clock = nowMs;
    const service = createKeyService({
      keys: {
        issueScopedKey: (input) => access.issueScopedKey(input as never),
        listKeys: (tenantId, appId, now) => access.listKeys(tenantId as never, appId, now),
        revokeKeyByPublicId: (tenantId, publicId) =>
          access.revokeKeyByPublicId(tenantId as never, publicId),
      },
      getMembership: (ws, account) => workspaceStore.getMembership(ws, account),
      getApplication: (ws, appId) => applicationStore.get(ws, appId),
      now: () => clock,
    });
    return { service, access, advance: (ms: number) => (clock += ms) };
  }

  it('issues a one-time secret and lists metadata without it', async () => {
    const h = harness();
    const created = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      name: 'ci',
    });
    expect(created.ok).toBe(true);
    if (!created.ok) return;
    expect(created.value.key).toMatch(/^hmk_/);
    expect(created.value.record.applicationId).toBe(applicationId);

    const list = await h.service.list(aliceId, workspaceId, applicationId);
    expect(list.ok).toBe(true);
    if (!list.ok) return;
    expect(list.value).toHaveLength(1);
    const record = list.value[0] as unknown as Record<string, unknown>;
    expect(record['key']).toBeUndefined();
    expect(record['keyHash']).toBeUndefined();
    expect(record['secret']).toBeUndefined();
    // The listed prefix is a fragment, never the whole secret.
    expect(created.value.key.startsWith(created.value.prefix)).toBe(true);
  });

  it('verifies the key with tenant and application scope, and rejects revocation', async () => {
    const h = harness();
    const created = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      name: 'agent',
    });
    if (!created.ok) throw new Error('create failed');
    const verified = await h.access.verifyApiKey(created.value.key);
    expect(verified.ok).toBe(true);
    if (!verified.ok) return;
    expect(verified.value.tenantId).toBe(workspaceId);
    expect(verified.value.applicationId).toBe(applicationId);

    const revoked = await h.service.revoke({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      keyId: created.value.record.publicId,
    });
    expect(revoked.ok).toBe(true);
    const afterRevoke = await h.access.verifyApiKey(created.value.key);
    expect(afterRevoke.ok).toBe(false);
  });

  it('rejects expired keys and cannot be tricked into extending expiry', async () => {
    const h = harness();
    const past = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      name: 'expired',
      expiresAtMs: 1,
    });
    expect(past.ok).toBe(false);

    // Insert an already-expired key directly to prove verification refuses it.
    const expired = await h.access.issueScopedKey({
      tenantId: workspaceId as never,
      name: 'expired',
      applicationId,
      createdByAccountId: aliceId,
      expiresAtMs: Date.now() - 1000,
    });
    if (!expired.ok) throw new Error('issue failed');
    const verified = await h.access.verifyApiKey(expired.value.key);
    expect(verified.ok).toBe(false);
  });

  it('denies cross-workspace revocation and non-member access', async () => {
    const h = harness();
    const created = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      name: 'mine',
    });
    if (!created.ok) throw new Error('create failed');

    const foreign = await h.service.revoke({
      actorAccountId: bobId,
      workspaceId,
      applicationId,
      keyId: created.value.record.publicId,
    });
    expect(foreign.ok).toBe(false);

    const foreignList = await h.service.list(bobId, workspaceId, applicationId);
    expect(foreignList.ok).toBe(false);
    // Bob's own workspace is unaffected.
    const ownList = await h.service.list(bobId, bobWorkspaceId, 'app_anything000000');
    expect(!ownList.ok && ownList.error.code === 'NOT_FOUND').toBe(true);
  });

  it('rotates with overlap and revokes the old key only when asked', async () => {
    const h = harness();
    const created = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      name: 'rot',
    });
    if (!created.ok) throw new Error('create failed');
    const rotation = await h.service.rotate({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      keyId: created.value.record.publicId,
    });
    expect(rotation.ok).toBe(true);
    if (!rotation.ok) return;
    // Overlap: the old key still verifies.
    expect((await h.access.verifyApiKey(created.value.key)).ok).toBe(true);
    expect((await h.access.verifyApiKey(rotation.value.key)).ok).toBe(true);

    const second = await h.service.rotate({
      actorAccountId: aliceId,
      workspaceId,
      applicationId,
      keyId: rotation.value.record.publicId,
      revokeOld: true,
    });
    expect(second.ok && second.value.revokedOld).toBe(true);
    expect((await h.access.verifyApiKey(rotation.value.key)).ok).toBe(false);
    expect((await h.access.verifyApiKey(second.ok ? second.value.key : '')).ok).toBe(true);
  });
});
