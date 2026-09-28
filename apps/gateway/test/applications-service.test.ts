// FE017 application tests over real PostgreSQL.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
import { createApplicationStore } from '../src/modules/identity/adapters/applications-postgres.js';
import { createWorkspaceService } from '../src/modules/identity/application/workspaces.js';
import { createApplicationService } from '../src/modules/identity/application/applications.js';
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

describePg('application service', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let bobId: string;
  let workspaceId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_applications');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_applications'), 8);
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
    const boot = await workspaces.bootstrap(aliceId, 'Alice Labs');
    if (!boot.ok) throw new Error('bootstrap failed');
    workspaceId = boot.value.workspaceId;
  });

  function apps(nowMs = 1_800_000_000_000) {
    const workspaceStore = createWorkspaceStore(pool);
    const applicationStore = createApplicationStore(pool);
    let clock = nowMs;
    const service = createApplicationService({
      store: applicationStore,
      getMembership: (ws, account) => workspaceStore.getMembership(ws, account),
      now: () => clock,
    });
    return { service, applicationStore, workspaceStore, advance: (ms: number) => (clock += ms) };
  }

  it('creates, lists and reads an application for a member', async () => {
    const h = apps();
    const created = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'Coding Agent',
      profile: 'coding-agent',
      environment: 'development',
    });
    expect(created.ok).toBe(true);
    if (!created.ok) return;
    expect(created.value.revision).toBe(1);
    const list = await h.service.list(aliceId, workspaceId);
    expect(list.ok && list.value.length === 1).toBe(true);
    const fetched = await h.service.get(aliceId, workspaceId, created.value.applicationId);
    expect(fetched.ok).toBe(true);
  });

  it('rejects invalid profiles/environments and duplicate active names', async () => {
    const h = apps();
    const bad = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'X',
      profile: 'other' as never,
      environment: 'development',
    });
    expect(bad.ok).toBe(false);
    await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'Dupe',
      profile: 'chat',
      environment: 'staging',
    });
    const dupe = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'dupe',
      profile: 'rag',
      environment: 'production',
    });
    expect(dupe.ok).toBe(false);
    if (!dupe.ok) expect(dupe.error.code).toBe('CONFLICT');
  });

  it('denies a non-member and a viewer write', async () => {
    const h = apps();
    const foreign = await h.service.create({
      actorAccountId: bobId,
      workspaceId,
      name: 'Sneaky',
      profile: 'chat',
      environment: 'development',
    });
    expect(foreign.ok).toBe(false);
    if (!foreign.ok) expect(foreign.error.code).toBe('FORBIDDEN');

    // Invite Bob as viewer; he can read but not write.
    const workspaceStore = createWorkspaceStore(pool);
    await workspaceStore.upsertActiveMembership(workspaceId, bobId, 'viewer', Date.now());
    const read = await h.service.get(bobId, workspaceId, 'app_missing000000');
    expect(!read.ok && read.error.code === 'NOT_FOUND').toBe(true);
    const write = await h.service.create({
      actorAccountId: bobId,
      workspaceId,
      name: 'Viewer App',
      profile: 'chat',
      environment: 'development',
    });
    expect(write.ok).toBe(false);
    if (!write.ok) expect(write.error.code).toBe('FORBIDDEN');
  });

  it('rejects a stale update and accepts a fresh one', async () => {
    const h = apps();
    const created = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'Agent',
      profile: 'coding-agent',
      environment: 'development',
    });
    if (!created.ok) throw new Error('create failed');
    const id = created.value.applicationId;
    const first = await h.service.update({
      actorAccountId: aliceId,
      workspaceId,
      applicationId: id,
      expectedRevision: 1,
      patch: { policyVersion: 'v2' },
    });
    expect(first.ok).toBe(true);
    if (first.ok) expect(first.value.revision).toBe(2);

    const stale = await h.service.update({
      actorAccountId: aliceId,
      workspaceId,
      applicationId: id,
      expectedRevision: 1,
      patch: { name: 'Renamed' },
    });
    expect(stale.ok).toBe(false);
    if (!stale.ok) expect(stale.error.code).toBe('STALE_REVISION');
  });

  it('archives an application and frees its name; workspace count reflects active apps', async () => {
    const h = apps();
    const created = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'Reusable',
      profile: 'chat',
      environment: 'staging',
    });
    if (!created.ok) throw new Error('create failed');
    const archived = await h.service.archive({
      actorAccountId: aliceId,
      workspaceId,
      applicationId: created.value.applicationId,
      expectedRevision: 1,
    });
    expect(archived.ok && archived.value.status === 'archived').toBe(true);
    const recreated = await h.service.create({
      actorAccountId: aliceId,
      workspaceId,
      name: 'Reusable',
      profile: 'chat',
      environment: 'staging',
    });
    expect(recreated.ok).toBe(true);

    const count = await h.applicationStore.countActive(workspaceId);
    expect(count).toBe(1);
  });
});
