// Connection store and service (FE070). Reads never return secret material; the
// only path to a secret is `decryptForUse`, which the transport uses at call time
// and which is never exposed over HTTP. Funding mode is explicit.
import { randomUUID } from 'node:crypto';
import type pg from 'pg';
import { can } from '../../identity/public.js';
import { validateEndpoint, type SecretStore, type WrappedSecret } from '../domain/connections.js';

export type ConnectionsErrorCode =
  | 'FORBIDDEN'
  | 'INVALID_REQUEST'
  | 'NOT_FOUND'
  | 'CONFLICT'
  | 'ENDPOINT_REJECTED'
  | 'PROTECTED';

export type ConnectionsResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: ConnectionsErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: ConnectionsErrorCode, message: string): ConnectionsResult<T> {
  return { ok: false, error: { code, message, retryable: code === 'CONFLICT' } };
}

export type ProviderFamily = 'openrouter' | 'openai' | 'anthropic' | 'openai-compatible';
export type FundingMode = 'byok' | 'platform';

export interface ConnectionRecord {
  readonly connectionId: string;
  readonly workspaceId: string;
  readonly applicationId: string | null;
  readonly provider: ProviderFamily;
  readonly label: string;
  readonly baseUrl: string | null;
  readonly models: readonly string[];
  readonly status: 'unverified' | 'ready' | 'invalid' | 'revoked';
  readonly fundingMode: FundingMode;
  readonly secretVersion: number;
  readonly createdAt: Date;
  readonly lastTestedAt: Date | null;
  readonly lastTestResult: string | null;
}

export interface ConnectionStore {
  create(input: {
    workspaceId: string;
    applicationId: string | null;
    provider: ProviderFamily;
    label: string;
    baseUrl: string | null;
    models: string[];
    fundingMode: FundingMode;
    wrapped: WrappedSecret;
    actorAccountId: string;
    nowMs: number;
  }): Promise<ConnectionRecord>;
  list(workspaceId: string, applicationId?: string): Promise<ConnectionRecord[]>;
  get(workspaceId: string, connectionId: string): Promise<ConnectionRecord | null>;
  /** Internal use only: returns wrapped ciphertext for the transport, never a value. */
  getWrapped(workspaceId: string, connectionId: string): Promise<WrappedSecret | null>;
  rotate(input: {
    workspaceId: string;
    connectionId: string;
    wrapped: WrappedSecret;
    actorAccountId: string;
    nowMs: number;
  }): Promise<ConnectionRecord | null>;
  revoke(input: {
    workspaceId: string;
    connectionId: string;
    actorAccountId: string;
    nowMs: number;
  }): Promise<ConnectionRecord | null>;
  recordTest(input: {
    workspaceId: string;
    connectionId: string;
    ok: boolean;
    detail: string;
    nowMs: number;
  }): Promise<ConnectionRecord | null>;
  audit(connectionId: string): Promise<{ action: string; detail: string | null; at: Date }[]>;
}

function mapConnection(row: Record<string, unknown>): ConnectionRecord {
  return {
    connectionId: row['id'] as string,
    workspaceId: row['tenant_id'] as string,
    applicationId: (row['application_id'] as string | null) ?? null,
    provider: row['provider'] as ProviderFamily,
    label: row['label'] as string,
    baseUrl: (row['base_url'] as string | null) ?? null,
    models: (row['models'] as string[]) ?? [],
    status: row['status'] as ConnectionRecord['status'],
    fundingMode: row['funding_mode'] as FundingMode,
    secretVersion: row['secret_version'] as number,
    createdAt: row['created_at'] as Date,
    lastTestedAt: (row['last_tested_at'] as Date | null) ?? null,
    lastTestResult: (row['last_test_result'] as string | null) ?? null,
  };
}

export function createConnectionStore(pool: pg.Pool): ConnectionStore {
  async function logAudit(
    connectionId: string,
    tenantId: string,
    action: string,
    actor: string,
    detail: string,
  ): Promise<void> {
    await pool.query(
      `INSERT INTO connections.audit (connection_id, tenant_id, action, actor_account_id, detail)
       VALUES ($1, $2, $3, $4, $5)`,
      [connectionId, tenantId, action, actor, detail],
    );
  }

  return {
    async create(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        const id = `con_${randomUUID().replace(/-/g, '').slice(0, 16)}`;
        const inserted = await client.query(
          `INSERT INTO connections.connections
             (id, tenant_id, application_id, provider, label, base_url, models, funding_mode, status,
              secret_version, created_by_account_id, created_at, updated_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'unverified', 1, $9,
                   to_timestamp($10 / 1000.0), to_timestamp($10 / 1000.0))
           RETURNING *`,
          [
            id,
            input.workspaceId,
            input.applicationId,
            input.provider,
            input.label,
            input.baseUrl,
            JSON.stringify(input.models),
            input.fundingMode,
            input.actorAccountId,
            input.nowMs,
          ],
        );
        await client.query(
          `INSERT INTO connections.secrets (connection_id, key_id, nonce, ciphertext, auth_tag, version)
           VALUES ($1, $2, $3, $4, $5, 1)`,
          [
            id,
            input.wrapped.keyId,
            input.wrapped.nonce,
            input.wrapped.ciphertext,
            input.wrapped.authTag,
          ],
        );
        await client.query('COMMIT');
        return mapConnection(inserted.rows[0] as Record<string, unknown>);
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },

    async list(workspaceId, applicationId) {
      const result = await pool.query(
        `SELECT * FROM connections.connections
          WHERE tenant_id = $1 AND ($2::text IS NULL OR application_id = $2)
          ORDER BY created_at ASC`,
        [workspaceId, applicationId ?? null],
      );
      return result.rows.map((row) => mapConnection(row as Record<string, unknown>));
    },

    async get(workspaceId, connectionId) {
      const result = await pool.query(
        `SELECT * FROM connections.connections WHERE tenant_id = $1 AND id = $2`,
        [workspaceId, connectionId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapConnection(row) : null;
    },

    async getWrapped(workspaceId, connectionId) {
      const result = await pool.query(
        `SELECT s.key_id, s.nonce, s.ciphertext, s.auth_tag
           FROM connections.secrets s
           JOIN connections.connections c ON c.id = s.connection_id
          WHERE c.tenant_id = $1 AND c.id = $2 AND c.status <> 'revoked'`,
        [workspaceId, connectionId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row
        ? {
            keyId: row['key_id'] as string,
            nonce: row['nonce'] as string,
            ciphertext: row['ciphertext'] as string,
            authTag: row['auth_tag'] as string,
          }
        : null;
    },

    async rotate(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        const updated = await client.query(
          `UPDATE connections.connections
              SET secret_version = secret_version + 1, status = 'unverified', updated_at = to_timestamp($3 / 1000.0)
            WHERE tenant_id = $1 AND id = $2 AND status <> 'revoked'
            RETURNING *`,
          [input.workspaceId, input.connectionId, input.nowMs],
        );
        const row = updated.rows[0] as Record<string, unknown> | undefined;
        if (!row) {
          await client.query('ROLLBACK');
          return null;
        }
        await client.query(
          `UPDATE connections.secrets
              SET key_id = $2, nonce = $3, ciphertext = $4, auth_tag = $5, version = version + 1, created_at = now()
            WHERE connection_id = $1`,
          [
            input.connectionId,
            input.wrapped.keyId,
            input.wrapped.nonce,
            input.wrapped.ciphertext,
            input.wrapped.authTag,
          ],
        );
        await client.query(
          `INSERT INTO connections.audit (connection_id, tenant_id, action, actor_account_id, detail)
           VALUES ($1, $2, 'rotate', $3, 'secret rotated')`,
          [input.connectionId, input.workspaceId, input.actorAccountId],
        );
        await client.query('COMMIT');
        return mapConnection(row);
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },

    async revoke(input) {
      const result = await pool.query(
        `UPDATE connections.connections
            SET status = 'revoked', updated_at = to_timestamp($3 / 1000.0)
          WHERE tenant_id = $1 AND id = $2 AND status <> 'revoked'
          RETURNING *`,
        [input.workspaceId, input.connectionId, input.nowMs],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      if (!row) return null;
      await logAudit(
        input.connectionId,
        input.workspaceId,
        'revoke',
        input.actorAccountId,
        'connection revoked',
      );
      return mapConnection(row);
    },

    async recordTest(input) {
      const result = await pool.query(
        `UPDATE connections.connections
            SET status = CASE WHEN $3 THEN 'ready' ELSE 'invalid' END,
                last_tested_at = to_timestamp($4 / 1000.0),
                last_test_result = $5,
                updated_at = to_timestamp($4 / 1000.0)
          WHERE tenant_id = $1 AND id = $2
          RETURNING *`,
        [input.workspaceId, input.connectionId, input.ok, input.nowMs, input.detail.slice(0, 400)],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapConnection(row) : null;
    },

    async audit(connectionId) {
      const result = await pool.query(
        `SELECT action, detail, recorded_at FROM connections.audit WHERE connection_id = $1 ORDER BY recorded_at DESC`,
        [connectionId],
      );
      return result.rows.map((row) => {
        const typed = row as Record<string, unknown>;
        return {
          action: typed['action'] as string,
          detail: (typed['detail'] as string | null) ?? null,
          at: typed['recorded_at'] as Date,
        };
      });
    },
  };
}

export interface ConnectionServiceDeps {
  readonly store: ConnectionStore;
  readonly secrets: SecretStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: 'owner' | 'admin' | 'developer' | 'viewer'; status: string } | null>;
  /** Platform-funded mode requires its own entitlement; default off. */
  readonly platformFundedEnabled: () => Promise<boolean> | boolean;
  readonly now?: () => number;
}

export interface ConnectionService {
  create(input: {
    actorAccountId: string;
    workspaceId: string;
    applicationId?: string | null;
    provider: ProviderFamily;
    label: string;
    baseUrl?: string | null;
    models: string[];
    secret: string;
    fundingMode: FundingMode;
    allowPrivateNetwork?: boolean;
  }): Promise<ConnectionsResult<ConnectionRecord>>;
  list(
    actorAccountId: string,
    workspaceId: string,
    applicationId?: string,
  ): Promise<ConnectionsResult<ConnectionRecord[]>>;
  get(
    actorAccountId: string,
    workspaceId: string,
    connectionId: string,
  ): Promise<ConnectionsResult<ConnectionRecord>>;
  rotate(input: {
    actorAccountId: string;
    workspaceId: string;
    connectionId: string;
    secret: string;
  }): Promise<ConnectionsResult<ConnectionRecord>>;
  revoke(input: {
    actorAccountId: string;
    workspaceId: string;
    connectionId: string;
  }): Promise<ConnectionsResult<ConnectionRecord>>;
  /** Test result is recorded; the actual probe is injected by the transport. */
  recordTest(input: {
    actorAccountId: string;
    workspaceId: string;
    connectionId: string;
    ok: boolean;
    detail: string;
    possibleCost: boolean;
  }): Promise<ConnectionsResult<ConnectionRecord>>;
}

export function createConnectionService(deps: ConnectionServiceDeps): ConnectionService {
  const now = deps.now ?? Date.now;

  async function membership(actorAccountId: string, workspaceId: string) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active')
      return fail<never>('FORBIDDEN', 'not a member of this workspace');
    return { ok: true as const, value: found };
  }

  return {
    async create(input) {
      const member = await membership(input.actorAccountId, input.workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'connection:write'))
        return fail('FORBIDDEN', 'role cannot create connections');
      if (input.label.trim().length === 0 || input.label.length > 200) {
        return fail('INVALID_REQUEST', 'label must be 1-200 characters');
      }
      if (input.secret.length < 8) return fail('INVALID_REQUEST', 'secret is required');
      if (input.models.length === 0)
        return fail('INVALID_REQUEST', 'at least one model id is required');
      if (input.fundingMode === 'platform') {
        const allowed = await deps.platformFundedEnabled();
        if (!allowed) {
          // Platform-funded mode is a separate, default-off entitlement: never
          // silently substitute platform funds for a customer key.
          return fail('FORBIDDEN', 'platform-funded inference is not enabled for this workspace');
        }
      }
      if (input.provider === 'openai-compatible' || (input.baseUrl ?? '') !== '') {
        const verdict = validateEndpoint(input.baseUrl ?? '', {
          allowPrivateNetwork: input.allowPrivateNetwork === true,
        });
        if (!verdict.allowed) return fail('ENDPOINT_REJECTED', verdict.reason);
      }
      const wrapped = deps.secrets.wrap(input.secret);
      const created = await deps.store.create({
        workspaceId: input.workspaceId,
        applicationId: input.applicationId ?? null,
        provider: input.provider,
        label: input.label.trim(),
        baseUrl: input.baseUrl ?? null,
        models: [...input.models],
        fundingMode: input.fundingMode,
        wrapped,
        actorAccountId: input.actorAccountId,
        nowMs: now(),
      });
      return { ok: true, value: created };
    },

    async list(actorAccountId, workspaceId, applicationId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'connection:read'))
        return fail('FORBIDDEN', 'role cannot read connections');
      return { ok: true, value: await deps.store.list(workspaceId, applicationId) };
    },

    async get(actorAccountId, workspaceId, connectionId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'connection:read'))
        return fail('FORBIDDEN', 'role cannot read connections');
      const found = await deps.store.get(workspaceId, connectionId);
      if (!found) return fail('NOT_FOUND', 'connection not found in this workspace');
      return { ok: true, value: found };
    },

    async rotate(input) {
      const member = await membership(input.actorAccountId, input.workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'connection:write'))
        return fail('FORBIDDEN', 'role cannot rotate connections');
      if (input.secret.length < 8) return fail('INVALID_REQUEST', 'secret is required');
      const rotated = await deps.store.rotate({
        workspaceId: input.workspaceId,
        connectionId: input.connectionId,
        wrapped: deps.secrets.wrap(input.secret),
        actorAccountId: input.actorAccountId,
        nowMs: now(),
      });
      if (!rotated) return fail('NOT_FOUND', 'connection not found or already revoked');
      return { ok: true, value: rotated };
    },

    async revoke(input) {
      const member = await membership(input.actorAccountId, input.workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'connection:write'))
        return fail('FORBIDDEN', 'role cannot revoke connections');
      const revoked = await deps.store.revoke({
        workspaceId: input.workspaceId,
        connectionId: input.connectionId,
        actorAccountId: input.actorAccountId,
        nowMs: now(),
      });
      if (!revoked) return fail('CONFLICT', 'connection not found or already revoked');
      return { ok: true, value: revoked };
    },

    async recordTest(input) {
      const member = await membership(input.actorAccountId, input.workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'connection:read'))
        return fail('FORBIDDEN', 'role cannot test connections');
      const updated = await deps.store.recordTest({
        workspaceId: input.workspaceId,
        connectionId: input.connectionId,
        ok: input.ok,
        detail: input.detail,
        nowMs: now(),
      });
      if (!updated) return fail('NOT_FOUND', 'connection not found');
      return { ok: true, value: updated };
    },
  };
}
