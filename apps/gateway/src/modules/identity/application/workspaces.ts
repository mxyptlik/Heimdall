// Workspace, membership and invitation service (FE016). Transactional bootstrap,
// role-guarded changes and last-owner protection live here; storage is behind
// the WorkspaceStore port.
import { generateSessionToken } from '../domain/identity.js';
import {
  INVITABLE_ROLES,
  can,
  canAssignRole,
  canRemoveMember,
  isRole,
  type Role,
} from '../domain/permissions.js';
import { identityFail, type IdentityResult } from './service.js';
import type { AccountRecord } from '../adapters/postgres.js';
import type {
  InvitationRecord,
  MemberRecord,
  MembershipRef,
  WorkspaceRecord,
  WorkspaceStore,
} from '../adapters/workspaces-postgres.js';

export const INVITATION_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export interface WorkspaceServiceDeps {
  readonly store: WorkspaceStore;
  readonly getAccount: (accountId: string) => Promise<AccountRecord | null>;
  readonly now?: () => number;
  readonly invitationTtlMs?: number;
  /** Optional active-application counter so `get` reports a real count. */
  readonly countApplications?: (workspaceId: string) => Promise<number>;
}

export interface CreatedInvitation {
  readonly invitation: InvitationRecord;
  /** Returned once so FE051 can email a single-use link; never logged. */
  readonly token: string;
}

export interface WorkspaceService {
  bootstrap(
    accountId: string,
    name: string,
  ): Promise<IdentityResult<{ workspaceId: string; created: boolean }>>;
  list(accountId: string): Promise<IdentityResult<WorkspaceRecord[]>>;
  get(accountId: string, workspaceId: string): Promise<IdentityResult<WorkspaceRecord>>;
  listMembers(actorAccountId: string, workspaceId: string): Promise<IdentityResult<MemberRecord[]>>;
  invite(input: {
    actorAccountId: string;
    workspaceId: string;
    email: string;
    role: Role;
  }): Promise<IdentityResult<CreatedInvitation>>;
  accept(accountId: string, token: string): Promise<IdentityResult<MembershipRef>>;
  changeRole(input: {
    actorAccountId: string;
    workspaceId: string;
    membershipId: string;
    role: Role;
  }): Promise<IdentityResult<MemberRecord>>;
  removeMember(input: {
    actorAccountId: string;
    workspaceId: string;
    membershipId: string;
  }): Promise<IdentityResult<{ removed: boolean }>>;
  revokeInvitation(input: {
    actorAccountId: string;
    workspaceId: string;
    invitationId: string;
  }): Promise<IdentityResult<{ revoked: boolean }>>;
}

export function createWorkspaceService(deps: WorkspaceServiceDeps): WorkspaceService {
  const now = deps.now ?? Date.now;
  const ttl = deps.invitationTtlMs ?? INVITATION_TTL_MS;

  async function membershipFor(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<IdentityResult<MembershipRef>> {
    const membership = await deps.store.getMembership(workspaceId, actorAccountId);
    if (!membership || membership.status !== 'active') {
      return identityFail('FORBIDDEN', 'not a member of this workspace');
    }
    return { ok: true, value: membership };
  }

  return {
    async bootstrap(accountId, name) {
      const trimmed = name.trim();
      if (trimmed.length === 0 || trimmed.length > 200) {
        return identityFail('INVALID_REQUEST', 'workspace name must be 1-200 characters');
      }
      const result = await deps.store.bootstrapWorkspace(accountId, trimmed, now());
      return { ok: true, value: result };
    },

    async list(accountId) {
      return { ok: true, value: await deps.store.listWorkspaces(accountId) };
    },

    async get(accountId, workspaceId) {
      const membership = await membershipFor(accountId, workspaceId);
      if (!membership.ok) return membership;
      const workspace = await deps.store.getWorkspace(workspaceId);
      if (!workspace) return identityFail('NOT_FOUND', 'workspace not found');
      return {
        ok: true,
        value: {
          workspaceId,
          name: workspace.name,
          status: workspace.status as WorkspaceRecord['status'],
          role: membership.value.role,
          createdAt: new Date(),
          memberCount: (await deps.store.listMembers(workspaceId)).length,
          applicationCount: deps.countApplications ? await deps.countApplications(workspaceId) : 0,
        },
      };
    },

    async listMembers(actorAccountId, workspaceId) {
      const membership = await membershipFor(actorAccountId, workspaceId);
      if (!membership.ok) return membership;
      if (!can(membership.value.role, 'member:read')) {
        return identityFail('FORBIDDEN', 'role cannot read members');
      }
      return { ok: true, value: await deps.store.listMembers(workspaceId) };
    },

    async invite({ actorAccountId, workspaceId, email, role }) {
      const membership = await membershipFor(actorAccountId, workspaceId);
      if (!membership.ok) return membership;
      if (!can(membership.value.role, 'member:invite')) {
        return identityFail('FORBIDDEN', 'role cannot invite members');
      }
      if (!isRole(role) || role === 'owner' || !INVITABLE_ROLES.includes(role)) {
        return identityFail('INVALID_REQUEST', 'only admin, developer or viewer may be invited');
      }
      const normalized = email.trim();
      if (normalized.length < 3 || normalized.length > 320 || !normalized.includes('@')) {
        return identityFail('INVALID_REQUEST', 'a valid email is required');
      }
      // Idempotent intent: an existing pending invitation for the same address is
      // returned rather than creating a second live token.
      const existing = await deps.store.findActiveInvitation(workspaceId, normalized);
      if (existing) return { ok: true, value: { invitation: existing, token: '' } };
      const token = generateSessionToken();
      const at = now();
      const invitation = await deps.store.createInvitation({
        workspaceId,
        email: normalized,
        role,
        token,
        nowMs: at,
        expiresAtMs: at + ttl,
        invitedByAccountId: actorAccountId,
      });
      return { ok: true, value: { invitation, token } };
    },

    async accept(accountId, token) {
      const account = await deps.getAccount(accountId);
      if (!account) return identityFail('NOT_FOUND', 'account not found');
      const invitation = await deps.store.claimInvitation(token, account.primaryEmail, now());
      if (!invitation) {
        // A single generic error avoids confirming whether a token exists.
        return identityFail(
          'INVALID_REQUEST',
          'invitation is unknown, expired, already used or for another address',
        );
      }
      // Defense in depth: the claim already matched the address exactly.
      if (invitation.email.toLowerCase() !== account.primaryEmail.toLowerCase()) {
        return identityFail('FORBIDDEN', 'invitation was issued for a different email address');
      }
      await deps.store.upsertActiveMembership(
        invitation.workspaceId,
        accountId,
        invitation.role,
        now(),
      );
      const membership = await deps.store.getMembership(invitation.workspaceId, accountId);
      if (!membership) return identityFail('NOT_FOUND', 'membership was not created');
      return { ok: true, value: membership };
    },

    async changeRole({ actorAccountId, workspaceId, membershipId, role }) {
      const membership = await membershipFor(actorAccountId, workspaceId);
      if (!membership.ok) return membership;
      if (!can(membership.value.role, 'member:role')) {
        return identityFail('FORBIDDEN', 'role cannot change member roles');
      }
      const target = await deps.store.getMembershipById(membershipId);
      if (!target || target.workspaceId !== workspaceId || target.status === 'removed') {
        return identityFail('NOT_FOUND', 'member not found in this workspace');
      }
      if (!canAssignRole(membership.value.role, target.role, role)) {
        return identityFail('FORBIDDEN', 'role change is not permitted');
      }
      if (
        target.role === 'owner' &&
        role !== 'owner' &&
        (await deps.store.countActiveOwners(workspaceId)) <= 1
      ) {
        return identityFail('CONFLICT', 'cannot demote the only owner');
      }
      await deps.store.updateMembershipRole(membershipId, role);
      const updated = (await deps.store.listMembers(workspaceId)).find(
        (m) => m.membershipId === membershipId,
      );
      if (!updated) return identityFail('NOT_FOUND', 'member not found after update');
      return { ok: true, value: updated };
    },

    async removeMember({ actorAccountId, workspaceId, membershipId }) {
      const membership = await membershipFor(actorAccountId, workspaceId);
      if (!membership.ok) return membership;
      if (!can(membership.value.role, 'member:remove')) {
        return identityFail('FORBIDDEN', 'role cannot remove members');
      }
      const target = await deps.store.getMembershipById(membershipId);
      if (!target || target.workspaceId !== workspaceId || target.status === 'removed') {
        return identityFail('NOT_FOUND', 'member not found in this workspace');
      }
      if (!canRemoveMember(membership.value.role, target.role)) {
        return identityFail('FORBIDDEN', 'cannot remove this member');
      }
      if (target.role === 'owner' && (await deps.store.countActiveOwners(workspaceId)) <= 1) {
        return identityFail('CONFLICT', 'cannot remove the only owner');
      }
      await deps.store.removeMembership(membershipId, now());
      return { ok: true, value: { removed: true } };
    },

    async revokeInvitation({ actorAccountId, workspaceId, invitationId }) {
      const membership = await membershipFor(actorAccountId, workspaceId);
      if (!membership.ok) return membership;
      if (!can(membership.value.role, 'member:invite')) {
        return identityFail('FORBIDDEN', 'role cannot revoke invitations');
      }
      const revoked = await deps.store.revokeInvitation(invitationId, workspaceId, now());
      if (!revoked) return identityFail('NOT_FOUND', 'no pending invitation to revoke');
      return { ok: true, value: { revoked } };
    },
  };
}
