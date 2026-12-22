// Workspace/membership/invitation PostgreSQL adapter (FE016).
import { randomUUID } from 'node:crypto';
import type { Pool } from 'pg';
import { hashToken } from '../domain/identity.js';
import type { Role } from '../domain/permissions.js';

export interface WorkspaceRecord {
  readonly workspaceId: string;
  readonly name: string;
  readonly status: 'active' | 'suspended' | 'pending-deletion';
  readonly role: Role;
  readonly createdAt: Date;
  readonly memberCount: number;
  readonly applicationCount: number;
}

export interface MemberRecord {
  readonly membershipId: string;
  readonly workspaceId: string;
  readonly accountId: string;
  readonly email: string;
  readonly displayName: string | null;
  readonly role: Role;
  readonly status: 'active' | 'invited' | 'removed';
  readonly joinedAt: Date;
}

export interface InvitationRecord {
  readonly invitationId: string;
  readonly workspaceId: string;
  readonly email: string;
  readonly role: Role;
  readonly status: 'sent' | 'accepted' | 'revoked' | 'expired';
  readonly createdAt: Date;
  readonly expiresAt: Date;
  readonly invitedByAccountId: string | null;
}

export interface MembershipRef {
  readonly membershipId: string;
  readonly workspaceId: string;
  readonly accountId: string;
  readonly role: Role;
  readonly status: 'active' | 'invited' | 'removed';
}

export interface WorkspaceStore {
  bootstrapWorkspace(
    accountId: string,
    name: string,
    nowMs: number,
  ): Promise<{ workspaceId: string; created: boolean }>;
  listWorkspaces(accountId: string): Promise<WorkspaceRecord[]>;
  getWorkspace(workspaceId: string): Promise<{ name: string; status: string } | null>;
  getMembership(workspaceId: string, accountId: string): Promise<MembershipRef | null>;
  getMembershipById(membershipId: string): Promise<MembershipRef | null>;
  listMembers(workspaceId: string): Promise<MemberRecord[]>;
  countActiveOwners(workspaceId: string): Promise<number>;
  upsertActiveMembership(
    workspaceId: string,
    accountId: string,
    role: Role,
    nowMs: number,
  ): Promise<string>;
  updateMembershipRole(membershipId: string, role: Role): Promise<void>;
  removeMembership(membershipId: string, nowMs: number): Promise<void>;
  createInvitation(input: {
    workspaceId: string;
    email: string;
    role: Role;
    token: string;
    nowMs: number;
    expiresAtMs: number;
    invitedByAccountId: string;
  }): Promise<InvitationRecord>;
  findActiveInvitation(workspaceId: string, email: string): Promise<InvitationRecord | null>;
  claimInvitation(token: string, email: string, nowMs: number): Promise<InvitationRecord | null>;
  revokeInvitation(invitationId: string, workspaceId: string, nowMs: number): Promise<boolean>;
}

function newId(prefix: string): string {
  return `${prefix}_${randomUUID().replace(/-/g, '').slice(0, 16)}`;
}

function mapInvitation(row: Record<string, unknown>): InvitationRecord {
  return {
    invitationId: row['id'] as string,
    workspaceId: row['workspace_id'] as string,
    email: row['email'] as string,
    role: row['role'] as Role,
    status: row['status'] as InvitationRecord['status'],
    createdAt: row['created_at'] as Date,
    expiresAt: row['expires_at'] as Date,
    invitedByAccountId: (row['invited_by_account_id'] as string | null) ?? null,
  };
}

export function createWorkspaceStore(pool: Pool): WorkspaceStore {
  return {
    async bootstrapWorkspace(accountId, name, nowMs) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        // Serialize bootstrap per account so concurrent first logins create one.
        await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [accountId]);
        const existing = await client.query(
          `SELECT m.workspace_id
             FROM identity.memberships m
             JOIN identity.workspaces w ON w.id = m.workspace_id
            WHERE m.account_id = $1 AND m.status = 'active' AND w.status = 'active'
            ORDER BY m.created_at ASC LIMIT 1`,
          [accountId],
        );
        if (existing.rows[0]) {
          await client.query('COMMIT');
          return {
            workspaceId: (existing.rows[0] as { workspace_id: string }).workspace_id,
            created: false,
          };
        }
        const workspaceId = newId('ws');
        await client.query(
          `INSERT INTO identity.workspaces (id, name, status, created_by_account_id, created_at, updated_at)
           VALUES ($1, $2, 'active', $3, to_timestamp($4 / 1000.0), to_timestamp($4 / 1000.0))`,
          [workspaceId, name, accountId, nowMs],
        );
        await client.query(
          `INSERT INTO identity.memberships (id, workspace_id, account_id, role, status, created_at, joined_at)
           VALUES ($1, $2, $3, 'owner', 'active', to_timestamp($4 / 1000.0), to_timestamp($4 / 1000.0))`,
          [newId('mem'), workspaceId, accountId, nowMs],
        );
        await client.query('COMMIT');
        return { workspaceId, created: true };
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },

    async listWorkspaces(accountId) {
      const result = await pool.query(
        `SELECT w.id, w.name, w.status, w.created_at, m.role,
                (SELECT count(*)::int FROM identity.memberships m2
                  WHERE m2.workspace_id = w.id AND m2.status = 'active') AS member_count,
                (SELECT count(*)::int FROM identity.applications a
                  WHERE a.workspace_id = w.id AND a.status = 'active') AS application_count
           FROM identity.memberships m
           JOIN identity.workspaces w ON w.id = m.workspace_id
          WHERE m.account_id = $1 AND m.status = 'active' AND w.status <> 'pending-deletion'
          ORDER BY w.created_at ASC`,
        [accountId],
      );
      return result.rows.map((row) => {
        const typed = row as Record<string, unknown>;
        return {
          workspaceId: typed['id'] as string,
          name: typed['name'] as string,
          status: typed['status'] as WorkspaceRecord['status'],
          role: typed['role'] as Role,
          createdAt: typed['created_at'] as Date,
          memberCount: typed['member_count'] as number,
          applicationCount: typed['application_count'] as number,
        };
      });
    },

    async getWorkspace(workspaceId) {
      const result = await pool.query(
        `SELECT name, status FROM identity.workspaces WHERE id = $1`,
        [workspaceId],
      );
      const row = result.rows[0] as { name: string; status: string } | undefined;
      return row ?? null;
    },

    async getMembership(workspaceId, accountId) {
      const result = await pool.query(
        `SELECT id, workspace_id, account_id, role, status FROM identity.memberships
          WHERE workspace_id = $1 AND account_id = $2`,
        [workspaceId, accountId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row
        ? {
            membershipId: row['id'] as string,
            workspaceId: row['workspace_id'] as string,
            accountId: row['account_id'] as string,
            role: row['role'] as Role,
            status: row['status'] as MembershipRef['status'],
          }
        : null;
    },

    async getMembershipById(membershipId) {
      const result = await pool.query(
        `SELECT id, workspace_id, account_id, role, status FROM identity.memberships WHERE id = $1`,
        [membershipId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row
        ? {
            membershipId: row['id'] as string,
            workspaceId: row['workspace_id'] as string,
            accountId: row['account_id'] as string,
            role: row['role'] as Role,
            status: row['status'] as MembershipRef['status'],
          }
        : null;
    },

    async listMembers(workspaceId) {
      const result = await pool.query(
        `SELECT m.id, m.workspace_id, m.account_id, a.primary_email, a.display_name, m.role, m.status, m.joined_at
           FROM identity.memberships m
           JOIN identity.accounts a ON a.id = m.account_id
          WHERE m.workspace_id = $1 AND m.status <> 'removed'
          ORDER BY m.created_at ASC`,
        [workspaceId],
      );
      return result.rows.map((row) => {
        const typed = row as Record<string, unknown>;
        return {
          membershipId: typed['id'] as string,
          workspaceId: typed['workspace_id'] as string,
          accountId: typed['account_id'] as string,
          email: typed['primary_email'] as string,
          displayName: (typed['display_name'] as string | null) ?? null,
          role: typed['role'] as Role,
          status: typed['status'] as MemberRecord['status'],
          joinedAt: (typed['joined_at'] as Date | null) ?? (typed['created_at'] as Date),
        };
      });
    },

    async countActiveOwners(workspaceId) {
      const result = await pool.query(
        `SELECT count(*)::int AS owners FROM identity.memberships
          WHERE workspace_id = $1 AND role = 'owner' AND status = 'active'`,
        [workspaceId],
      );
      return (result.rows[0] as { owners: number }).owners;
    },

    async upsertActiveMembership(workspaceId, accountId, role, nowMs) {
      const result = await pool.query(
        `INSERT INTO identity.memberships (id, workspace_id, account_id, role, status, created_at, joined_at)
         VALUES ($1, $2, $3, $4, 'active', to_timestamp($5 / 1000.0), to_timestamp($5 / 1000.0))
         ON CONFLICT (workspace_id, account_id)
         DO UPDATE SET role = EXCLUDED.role, status = 'active', removed_at = NULL, joined_at = EXCLUDED.joined_at
         RETURNING id`,
        [newId('mem'), workspaceId, accountId, role, nowMs],
      );
      return (result.rows[0] as { id: string }).id;
    },

    async updateMembershipRole(membershipId, role) {
      await pool.query(`UPDATE identity.memberships SET role = $2 WHERE id = $1`, [
        membershipId,
        role,
      ]);
    },

    async removeMembership(membershipId, nowMs) {
      await pool.query(
        `UPDATE identity.memberships SET status = 'removed', removed_at = to_timestamp($2 / 1000.0) WHERE id = $1`,
        [membershipId, nowMs],
      );
    },

    async createInvitation(input) {
      const id = newId('inv');
      const result = await pool.query(
        `INSERT INTO identity.invitations
           (id, workspace_id, email, role, token_hash, status, created_at, expires_at, invited_by_account_id)
         VALUES ($1, $2, $3, $4, $5, 'sent', to_timestamp($6 / 1000.0), to_timestamp($7 / 1000.0), $8)
         RETURNING *`,
        [
          id,
          input.workspaceId,
          input.email,
          input.role,
          hashToken(input.token),
          input.nowMs,
          input.expiresAtMs,
          input.invitedByAccountId,
        ],
      );
      return mapInvitation(result.rows[0] as Record<string, unknown>);
    },

    async findActiveInvitation(workspaceId, email) {
      const result = await pool.query(
        `SELECT * FROM identity.invitations
          WHERE workspace_id = $1 AND lower(email) = lower($2) AND status = 'sent' AND expires_at > now()
          ORDER BY created_at DESC LIMIT 1`,
        [workspaceId, email],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapInvitation(row) : null;
    },

    async claimInvitation(token, email, nowMs) {
      const result = await pool.query(
        `UPDATE identity.invitations
            SET status = 'accepted', accepted_at = to_timestamp($3 / 1000.0)
          WHERE token_hash = $1 AND status = 'sent' AND expires_at > to_timestamp($3 / 1000.0)
            AND lower(email) = lower($2)
          RETURNING *`,
        [hashToken(token), email, nowMs],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapInvitation(row) : null;
    },

    async revokeInvitation(invitationId, workspaceId, nowMs) {
      // The workspace predicate is required. Without it an admin of one workspace
      // could revoke a pending invitation belonging to another by id alone, which
      // is cross-tenant denial — the same rule every sibling operation follows.
      const result = await pool.query(
        `UPDATE identity.invitations SET status = 'revoked', revoked_at = to_timestamp($3 / 1000.0)
          WHERE id = $1 AND workspace_id = $2 AND status = 'sent'`,
        [invitationId, workspaceId, nowMs],
      );
      return (result.rowCount ?? 0) > 0;
    },
  };
}
