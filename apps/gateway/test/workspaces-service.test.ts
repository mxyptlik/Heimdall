// FE016 workspace/membership/invitation tests over real PostgreSQL.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
import { createWorkspaceService } from '../src/modules/identity/application/workspaces.js';
import { can, canAssignRole, canRemoveMember } from '../src/modules/identity/domain/permissions.js';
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

describePg('workspace service', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let bobId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_workspaces');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_workspaces'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const accounts = createIdentityStore(pool);
    aliceId = (await accounts.upsertAccountFromIdentity(ALICE, Date.now())).accountId;
    bobId = (await accounts.upsertAccountFromIdentity(BOB, Date.now())).accountId;
  });

  function service(nowMs = 1_800_000_000_000) {
    const accounts = createIdentityStore(pool);
    let clock = nowMs;
    const workspaces = createWorkspaceService({
      store: createWorkspaceStore(pool),
      getAccount: (id) => accounts.getAccount(id),
      now: () => clock,
    });
    return { workspaces, advance: (ms: number) => (clock += ms) };
  }

  it('bootstraps one workspace per account even under concurrency', async () => {
    const { workspaces } = service();
    const [a, b] = await Promise.all([
      workspaces.bootstrap(aliceId, 'Alice Workspace'),
      workspaces.bootstrap(aliceId, 'Alice Workspace'),
    ]);
    expect(a.ok && b.ok).toBe(true);
    if (!a.ok || !b.ok) return;
    expect(a.value.workspaceId).toBe(b.value.workspaceId);
    const list = await workspaces.list(aliceId);
    expect(list.ok && list.value.length === 1).toBe(true);
    if (!list.ok) return;
    expect(list.value[0]?.role).toBe('owner');
  });

  it('isolates two workspaces and hides non-membership', async () => {
    const { workspaces } = service();
    const alice = await workspaces.bootstrap(aliceId, 'Alice');
    const bob = await workspaces.bootstrap(bobId, 'Bob');
    if (!alice.ok || !bob.ok) throw new Error('bootstrap failed');
    const foreign = await workspaces.get(aliceId, bob.value.workspaceId);
    expect(foreign.ok).toBe(false);
    if (!foreign.ok) expect(foreign.error.code).toBe('FORBIDDEN');
    const own = await workspaces.get(aliceId, alice.value.workspaceId);
    expect(own.ok).toBe(true);
  });

  it('refuses to revoke an invitation that belongs to another workspace', async () => {
    // The store's UPDATE must carry the workspace predicate: without it an admin of
    // one workspace could revoke a pending invitation in another by id alone, which
    // is cross-tenant denial.
    const h = service();
    const alpha = await h.workspaces.bootstrap(aliceId, 'Alpha');
    const beta = await h.workspaces.bootstrap(bobId, 'Beta');
    if (!alpha.ok || !beta.ok) throw new Error('bootstrap failed');

    const invite = await h.workspaces.invite({
      actorAccountId: bobId,
      workspaceId: beta.value.workspaceId,
      email: 'invitee@example.test',
      role: 'developer',
    });
    expect(invite.ok).toBe(true);
    if (!invite.ok) return;

    // Alice is a legitimate admin of her own workspace and supplies Beta's id.
    const crossTenant = await h.workspaces.revokeInvitation({
      actorAccountId: aliceId,
      workspaceId: alpha.value.workspaceId,
      invitationId: invite.value.invitation.invitationId,
    });
    expect(crossTenant.ok).toBe(false);
    if (crossTenant.ok) return;
    expect(crossTenant.error.code).toBe('NOT_FOUND');

    // The invitation is untouched: Beta's admin can still revoke it.
    const ownRevoke = await h.workspaces.revokeInvitation({
      actorAccountId: bobId,
      workspaceId: beta.value.workspaceId,
      invitationId: invite.value.invitation.invitationId,
    });
    expect(ownRevoke.ok).toBe(true);
  });

  it('invites, accepts once, and rejects replay, expiry and mismatched email', async () => {
    const h = service();
    const ws = await h.workspaces.bootstrap(aliceId, 'Team');
    if (!ws.ok) throw new Error('bootstrap failed');
    const invite = await h.workspaces.invite({
      actorAccountId: aliceId,
      workspaceId: ws.value.workspaceId,
      email: BOB.email,
      role: 'developer',
    });
    expect(invite.ok).toBe(true);
    if (!invite.ok) return;
    expect(invite.value.token).not.toBe('');

    // Wrong account cannot accept someone else's invitation.
    const wrong = await h.workspaces.accept(aliceId, invite.value.token);
    expect(wrong.ok).toBe(false);

    const accepted = await h.workspaces.accept(bobId, invite.value.token);
    expect(accepted.ok).toBe(true);
    if (accepted.ok) expect(accepted.value.role).toBe('developer');

    const replay = await h.workspaces.accept(bobId, invite.value.token);
    expect(replay.ok).toBe(false);

    // Expiry: a fresh invitation is unusable after its TTL.
    const second = await h.workspaces.invite({
      actorAccountId: aliceId,
      workspaceId: ws.value.workspaceId,
      email: 'carol@example.test',
      role: 'viewer',
    });
    if (!second.ok) throw new Error('second invite failed');
    h.advance(8 * 24 * 60 * 60 * 1000);
    const carol = await createIdentityStore(pool).upsertAccountFromIdentity(
      {
        provider: 'local-test',
        subject: 'local|carol',
        email: 'carol@example.test',
        emailVerified: true,
        fullName: 'Carol',
      },
      Date.now(),
    );
    const expired = await h.workspaces.accept(carol.accountId, second.value.token);
    expect(expired.ok).toBe(false);
  });

  it('enforces role transitions and last-owner protection', async () => {
    const h = service();
    const ws = await h.workspaces.bootstrap(aliceId, 'Team');
    if (!ws.ok) throw new Error('bootstrap failed');
    const workspaceId = ws.value.workspaceId;
    const invite = await h.workspaces.invite({
      actorAccountId: aliceId,
      workspaceId,
      email: BOB.email,
      role: 'developer',
    });
    if (!invite.ok) throw new Error('invite failed');
    await h.workspaces.accept(bobId, invite.value.token);
    const members = await h.workspaces.listMembers(aliceId, workspaceId);
    if (!members.ok) throw new Error('members failed');
    const bobMembership = members.value.find((m) => m.accountId === bobId);
    const aliceMembership = members.value.find((m) => m.accountId === aliceId);
    if (!bobMembership || !aliceMembership) throw new Error('membership missing');

    // A developer cannot change roles.
    const devAttempt = await h.workspaces.changeRole({
      actorAccountId: bobId,
      workspaceId,
      membershipId: aliceMembership.membershipId,
      role: 'viewer',
    });
    expect(devAttempt.ok).toBe(false);

    // Ownership cannot be granted through a role change.
    const grantOwner = await h.workspaces.changeRole({
      actorAccountId: aliceId,
      workspaceId,
      membershipId: bobMembership.membershipId,
      role: 'owner',
    });
    expect(grantOwner.ok).toBe(false);

    // Changing one's own role away from owner is refused while sole owner.
    const demoteSelf = await h.workspaces.changeRole({
      actorAccountId: aliceId,
      workspaceId,
      membershipId: aliceMembership.membershipId,
      role: 'admin',
    });
    expect(demoteSelf.ok).toBe(false);

    // A valid change works, and removal takes effect.
    const change = await h.workspaces.changeRole({
      actorAccountId: aliceId,
      workspaceId,
      membershipId: bobMembership.membershipId,
      role: 'viewer',
    });
    expect(change.ok).toBe(true);
    const removed = await h.workspaces.removeMember({
      actorAccountId: aliceId,
      workspaceId,
      membershipId: bobMembership.membershipId,
    });
    expect(removed.ok).toBe(true);
    const after = await h.workspaces.get(bobId, workspaceId);
    expect(after.ok).toBe(false);
  });

  it('refuses inviting the owner role and unknown roles', async () => {
    const h = service();
    const ws = await h.workspaces.bootstrap(aliceId, 'Team');
    if (!ws.ok) throw new Error('bootstrap failed');
    for (const role of ['owner', 'root'] as const) {
      const result = await h.workspaces.invite({
        actorAccountId: aliceId,
        workspaceId: ws.value.workspaceId,
        email: 'x@example.test',
        role: role as never,
      });
      expect(result.ok).toBe(false);
    }
  });
});

describe('permission matrix', () => {
  it('denies by default and separates developer from admin', () => {
    expect(can('viewer', 'key:write')).toBe(false);
    expect(can('developer', 'key:write')).toBe(true);
    expect(can('developer', 'member:invite')).toBe(false);
    expect(can('admin', 'member:invite')).toBe(true);
    expect(can('admin', 'workspace:transfer')).toBe(false);
    expect(can('owner', 'workspace:transfer')).toBe(true);
    expect(can('admin', 'data:delete')).toBe(false);
    expect(can('owner', 'data:delete')).toBe(true);
  });

  it('guards role assignment and removal', () => {
    expect(canAssignRole('admin', 'owner', 'viewer')).toBe(false);
    expect(canAssignRole('admin', 'developer', 'viewer')).toBe(true);
    expect(canAssignRole('developer', 'viewer', 'admin')).toBe(false);
    expect(canAssignRole('owner', 'admin', 'viewer')).toBe(true);
    expect(canAssignRole('owner', 'viewer', 'owner')).toBe(false);
    expect(canRemoveMember('admin', 'owner')).toBe(false);
    expect(canRemoveMember('admin', 'developer')).toBe(true);
    expect(canRemoveMember('developer', 'viewer')).toBe(false);
  });
});
