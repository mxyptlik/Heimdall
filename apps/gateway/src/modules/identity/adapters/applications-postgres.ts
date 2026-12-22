// Applications PostgreSQL adapter (FE017). Optimistic concurrency on `revision`
// makes a stale edit explicit instead of overwriting a newer version.
import { randomUUID } from 'node:crypto';
import type { Pool } from 'pg';

export type ApplicationProfile = 'coding-agent' | 'chat' | 'rag';
export type EnvironmentLabel = 'development' | 'staging' | 'production';

export interface ApplicationRecord {
  readonly applicationId: string;
  readonly workspaceId: string;
  readonly name: string;
  readonly profile: ApplicationProfile;
  readonly environment: EnvironmentLabel;
  readonly policyVersion: string | null;
  readonly status: 'active' | 'archived';
  readonly revision: number;
  readonly createdAt: Date;
  readonly updatedAt: Date;
}

export interface ApplicationPatch {
  readonly name?: string | undefined;
  readonly environment?: EnvironmentLabel | undefined;
  readonly policyVersion?: string | null;
  readonly status?: 'active' | 'archived' | undefined;
}

export type ApplicationWriteResult =
  | { readonly ok: true; readonly value: ApplicationRecord }
  | { readonly ok: false; readonly reason: 'stale' | 'duplicate-name' | 'not-found' };

export interface ApplicationStore {
  create(input: {
    workspaceId: string;
    name: string;
    profile: ApplicationProfile;
    environment: EnvironmentLabel;
    nowMs: number;
  }): Promise<ApplicationRecord | 'duplicate-name'>;
  list(workspaceId: string): Promise<ApplicationRecord[]>;
  get(workspaceId: string, applicationId: string): Promise<ApplicationRecord | null>;
  update(input: {
    workspaceId: string;
    applicationId: string;
    patch: ApplicationPatch;
    expectedRevision: number;
    nowMs: number;
  }): Promise<ApplicationWriteResult>;
  countActive(workspaceId: string): Promise<number>;
}

function mapRow(row: Record<string, unknown>): ApplicationRecord {
  return {
    applicationId: row['id'] as string,
    workspaceId: row['workspace_id'] as string,
    name: row['name'] as string,
    profile: row['profile'] as ApplicationProfile,
    environment: row['environment'] as EnvironmentLabel,
    policyVersion: (row['policy_version'] as string | null) ?? null,
    status: row['status'] as ApplicationRecord['status'],
    revision: row['revision'] as number,
    createdAt: row['created_at'] as Date,
    updatedAt: row['updated_at'] as Date,
  };
}

export function createApplicationStore(pool: Pool): ApplicationStore {
  return {
    async create(input) {
      const id = `app_${randomUUID().replace(/-/g, '').slice(0, 16)}`;
      try {
        const result = await pool.query(
          `INSERT INTO identity.applications
             (id, workspace_id, name, profile, environment, status, revision, created_at, updated_at)
           VALUES ($1, $2, $3, $4, $5, 'active', 1, to_timestamp($6 / 1000.0), to_timestamp($6 / 1000.0))
           RETURNING *`,
          [id, input.workspaceId, input.name, input.profile, input.environment, input.nowMs],
        );
        return mapRow(result.rows[0] as Record<string, unknown>);
      } catch (error) {
        if ((error as { code?: string }).code === '23505') return 'duplicate-name';
        throw error;
      }
    },

    async list(workspaceId) {
      const result = await pool.query(
        `SELECT * FROM identity.applications WHERE workspace_id = $1 ORDER BY created_at ASC`,
        [workspaceId],
      );
      return result.rows.map((row) => mapRow(row as Record<string, unknown>));
    },

    async get(workspaceId, applicationId) {
      const result = await pool.query(
        `SELECT * FROM identity.applications WHERE workspace_id = $1 AND id = $2`,
        [workspaceId, applicationId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapRow(row) : null;
    },

    async update(input) {
      const { patch } = input;
      let result;
      try {
        result = await pool.query(
          `UPDATE identity.applications
              SET name = COALESCE($4, name),
                  environment = COALESCE($5, environment),
                  policy_version = CASE WHEN $6::boolean THEN $7 ELSE policy_version END,
                  status = COALESCE($8, status),
                  revision = revision + 1,
                  updated_at = to_timestamp($9 / 1000.0)
            WHERE workspace_id = $1 AND id = $2 AND revision = $3
            RETURNING *`,
          [
            input.workspaceId,
            input.applicationId,
            input.expectedRevision,
            patch.name ?? null,
            patch.environment ?? null,
            'policyVersion' in patch,
            patch.policyVersion ?? null,
            patch.status ?? null,
            input.nowMs,
          ],
        );
      } catch (error) {
        if ((error as { code?: string }).code === '23505')
          return { ok: false, reason: 'duplicate-name' };
        throw error;
      }
      if (result.rows[0])
        return { ok: true, value: mapRow(result.rows[0] as Record<string, unknown>) };
      // No row updated: either the revision is stale or the application is gone.
      const exists = await pool.query(
        `SELECT 1 FROM identity.applications WHERE workspace_id = $1 AND id = $2`,
        [input.workspaceId, input.applicationId],
      );
      return { ok: false, reason: exists.rows[0] ? 'stale' : 'not-found' };
    },

    async countActive(workspaceId) {
      const result = await pool.query(
        `SELECT count(*)::int AS count FROM identity.applications WHERE workspace_id = $1 AND status = 'active'`,
        [workspaceId],
      );
      return (result.rows[0] as { count: number }).count;
    },
  };
}
