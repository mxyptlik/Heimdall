// Tenant authentication, policy repository, and secrets (T022). PostgreSQL
// adapter behind the access module boundary. API keys are salted only by
// their randomness: 256-bit secrets stored as SHA-256 hex digests, compared
// in constant time. Secret VALUES never touch the database or error paths:
// credential refs store environment variable names, resolved at call time.
// Policy rows are immutable once published; new versions supersede. Rate
// quotas reserve atomically in a single statement for concurrency safety.
import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';
import {
  makeError,
  validatorFor,
  type HeimdallError,
  type PolicyRule,
  type PolicyVersion,
  type TenantId,
} from '@heimdall/contracts';
import type pg from 'pg';

export type AccessResult<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly error: HeimdallError };

/**
 * The store's error vocabulary. It is expressed in the contract's `ErrorCode`, so a
 * duplicate immutable publication uses `IDEMPOTENCY_CONFLICT` — "this exact write
 * already exists" — which callers can map to 409. A vocabulary that could not say
 * "conflict" forced every caller to misreport it as malformed input.
 */
function fail<T>(
  code: 'INVALID_REQUEST' | 'POLICY_DENIED' | 'IDEMPOTENCY_CONFLICT',
  message: string,
): AccessResult<T> {
  return { ok: false, error: makeError(code, message) };
}

export interface ApiKey {
  readonly keyHash: string;
  readonly tenantId: TenantId;
  readonly name: string;
  readonly isAdmin: boolean;
  /** Application scope (FE018); null means a tenant-only (default path) key. */
  readonly applicationId: string | null;
  readonly publicId: string | null;
  readonly expiresAt: Date | null;
}

export interface IssuedKey extends ApiKey {
  /** Plaintext secret, returned once at issuance and never stored. */
  readonly key: string;
  /** Safe display fragment (never the full secret). */
  readonly prefix: string;
}

export interface ApiKeyMetadata {
  readonly publicId: string;
  readonly prefix: string;
  readonly name: string;
  readonly tenantId: TenantId;
  readonly applicationId: string | null;
  readonly createdAt: Date;
  readonly expiresAt: Date | null;
  readonly lastUsedAt: Date | null;
  readonly status: 'active' | 'revoked' | 'expired';
  readonly createdByAccountId: string | null;
}

export interface ScopeKeyInput {
  readonly tenantId: TenantId;
  readonly name: string;
  readonly applicationId: string | null;
  readonly createdByAccountId: string | null;
  readonly expiresAtMs: number | null;
  readonly isAdmin?: boolean;
}

function newPublicId(): string {
  return `key_${randomBytes(12).toString('hex')}`;
}

function statusOf(
  revokedAt: Date | null,
  expiresAt: Date | null,
  nowMs: number,
): ApiKeyMetadata['status'] {
  if (revokedAt !== null) return 'revoked';
  if (expiresAt !== null && expiresAt.getTime() <= nowMs) return 'expired';
  return 'active';
}

export function hashApiKey(presented: string): string {
  return createHash('sha256').update(presented, 'utf8').digest('hex');
}

export function createAccessStore(pool: pg.Pool) {
  async function ensureTenant(tenantId: TenantId): Promise<void> {
    await pool.query('INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT (id) DO NOTHING', [
      tenantId,
    ]);
  }

  async function issueApiKey(
    tenantId: TenantId,
    name: string,
    isAdmin: boolean,
  ): Promise<AccessResult<IssuedKey>> {
    if (name.length === 0 || name.length > 128) {
      return fail('INVALID_REQUEST', 'key name must be 1..128 characters');
    }
    await ensureTenant(tenantId);
    const key = `hmk_${randomBytes(32).toString('hex')}`;
    const keyHash = hashApiKey(key);
    await pool.query(
      `INSERT INTO access.gateway_api_keys (key_hash, tenant_id, name, is_admin)
       VALUES ($1, $2, $3, $4)`,
      [keyHash, tenantId, name, isAdmin],
    );
    return {
      ok: true,
      value: {
        keyHash,
        tenantId,
        name,
        isAdmin,
        applicationId: null,
        publicId: null,
        expiresAt: null,
        key,
        prefix: key.slice(0, 12),
      },
    };
  }

  /** Issue an application-scoped customer key (FE018). Secret returned once. */
  async function issueScopedKey(input: ScopeKeyInput): Promise<AccessResult<IssuedKey>> {
    if (input.name.length === 0 || input.name.length > 128) {
      return fail('INVALID_REQUEST', 'key name must be 1..128 characters');
    }
    await ensureTenant(input.tenantId);
    const key = `hmk_${randomBytes(32).toString('hex')}`;
    const keyHash = hashApiKey(key);
    const publicId = newPublicId();
    const prefix = key.slice(0, 12);
    const expiresAt = input.expiresAtMs === null ? null : new Date(input.expiresAtMs);
    await pool.query(
      `INSERT INTO access.gateway_api_keys
         (key_hash, tenant_id, name, is_admin, public_id, prefix, application_id, expires_at, created_by_account_id)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)`,
      [
        keyHash,
        input.tenantId,
        input.name,
        input.isAdmin ?? false,
        publicId,
        prefix,
        input.applicationId,
        expiresAt,
        input.createdByAccountId,
      ],
    );
    return {
      ok: true,
      value: {
        keyHash,
        tenantId: input.tenantId,
        name: input.name,
        isAdmin: input.isAdmin ?? false,
        applicationId: input.applicationId,
        publicId,
        expiresAt,
        key,
        prefix,
      },
    };
  }

  /** Tenant-scoped key metadata; never returns the secret or its digest. */
  async function listKeys(
    tenantId: TenantId,
    applicationId: string | null,
    nowMs: number,
  ): Promise<ApiKeyMetadata[]> {
    const rows = await pool.query(
      `SELECT public_id, prefix, name, tenant_id, application_id, created_at, expires_at,
              last_used_at, revoked_at, created_by_account_id
         FROM access.gateway_api_keys
        WHERE tenant_id = $1 AND ($2::text IS NULL OR application_id = $2)
        ORDER BY created_at ASC`,
      [tenantId, applicationId],
    );
    return rows.rows.map((row) => {
      const typed = row as Record<string, unknown>;
      const revokedAt = (typed['revoked_at'] as Date | null) ?? null;
      const expiresAt = (typed['expires_at'] as Date | null) ?? null;
      return {
        publicId: (typed['public_id'] as string | null) ?? '',
        prefix: (typed['prefix'] as string | null) ?? '',
        name: typed['name'] as string,
        tenantId: typed['tenant_id'] as TenantId,
        applicationId: (typed['application_id'] as string | null) ?? null,
        createdAt: typed['created_at'] as Date,
        expiresAt,
        lastUsedAt: (typed['last_used_at'] as Date | null) ?? null,
        status: statusOf(revokedAt, expiresAt, nowMs),
        createdByAccountId: (typed['created_by_account_id'] as string | null) ?? null,
      } satisfies ApiKeyMetadata;
    });
  }

  /** Revoke by public id within a tenant; cross-tenant ids never match. */
  async function revokeKeyByPublicId(tenantId: TenantId, publicId: string): Promise<boolean> {
    const result = await pool.query(
      `UPDATE access.gateway_api_keys SET revoked_at = now()
        WHERE tenant_id = $1 AND public_id = $2 AND revoked_at IS NULL`,
      [tenantId, publicId],
    );
    return (result.rowCount ?? 0) > 0;
  }

  async function verifyApiKey(presented: string): Promise<AccessResult<ApiKey>> {
    // Indexed exact lookup on the digest: verification cost is constant in
    // the number of installed keys. The constant-time comparison stays as
    // defense in depth.
    const presentedHash = hashApiKey(presented);
    const rows = await pool.query(
      `SELECT key_hash, tenant_id, name, is_admin, application_id, public_id, expires_at, revoked_at
       FROM access.gateway_api_keys WHERE key_hash = $1 AND revoked_at IS NULL`,
      [presentedHash],
    );
    const row = rows.rows[0] as
      | {
          key_hash: string;
          tenant_id: string;
          name: string;
          is_admin: boolean;
          application_id: string | null;
          public_id: string | null;
          expires_at: Date | null;
        }
      | undefined;
    if (!row) return fail('POLICY_DENIED', 'unknown or revoked API key');
    const stored = Buffer.from(row.key_hash, 'utf8');
    const candidate = Buffer.from(presentedHash, 'utf8');
    if (stored.length !== candidate.length || !timingSafeEqual(stored, candidate)) {
      return fail('POLICY_DENIED', 'unknown or revoked API key');
    }
    if (row.expires_at !== null && row.expires_at.getTime() <= Date.now()) {
      return fail('POLICY_DENIED', 'API key has expired');
    }
    // Best-effort last-used tracking; a failure here never blocks authentication.
    if (row.public_id !== null) {
      await pool
        .query(`UPDATE access.gateway_api_keys SET last_used_at = now() WHERE public_id = $1`, [
          row.public_id,
        ])
        .catch(() => undefined);
    }
    return {
      ok: true,
      value: {
        keyHash: row.key_hash,
        tenantId: row.tenant_id as TenantId,
        name: row.name,
        isAdmin: row.is_admin,
        applicationId: row.application_id ?? null,
        publicId: row.public_id ?? null,
        expiresAt: row.expires_at ?? null,
      },
    };
  }

  async function revokeApiKey(keyHash: string): Promise<void> {
    await pool.query(`UPDATE access.gateway_api_keys SET revoked_at = now() WHERE key_hash = $1`, [
      keyHash,
    ]);
  }

  async function publishPolicy(
    tenantId: TenantId,
    version: PolicyVersion,
    rule: PolicyRule,
    admin: boolean,
  ): Promise<AccessResult<void>> {
    if (!admin) return fail('POLICY_DENIED', 'policy publication requires an admin key');
    return insertPolicyVersion(tenantId, version, rule);
  }

  async function getPolicy(tenantId: TenantId, version: PolicyVersion): Promise<PolicyRule | null> {
    const rows = await pool.query(
      `SELECT rule FROM access.policy_versions WHERE tenant_id = $1 AND id = $2`,
      [tenantId, version],
    );
    const row = rows.rows[0] as { rule: PolicyRule } | undefined;
    return row ? (row.rule as PolicyRule) : null;
  }

  async function latestPolicyVersion(tenantId: TenantId): Promise<PolicyVersion | null> {
    const rows = await pool.query(
      `SELECT id FROM access.policy_versions WHERE tenant_id = $1 ORDER BY created_at DESC, id DESC LIMIT 1`,
      [tenantId],
    );
    const row = rows.rows[0] as { id: PolicyVersion } | undefined;
    return row ? row.id : null;
  }

  /** Immutable version list (FE019), newest first. */
  async function listPolicyVersions(
    tenantId: TenantId,
  ): Promise<{ version: PolicyVersion; rule: PolicyRule; createdAt: Date }[]> {
    const rows = await pool.query(
      `SELECT id, rule, created_at FROM access.policy_versions
        WHERE tenant_id = $1 ORDER BY created_at DESC, id DESC`,
      [tenantId],
    );
    return rows.rows.map((row) => {
      const typed = row as { id: PolicyVersion; rule: PolicyRule; created_at: Date };
      return { version: typed.id, rule: typed.rule, createdAt: typed.created_at };
    });
  }

  /** Insert an immutable version without the admin check (authorization is the caller's). */
  async function insertPolicyVersion(
    tenantId: TenantId,
    version: PolicyVersion,
    rule: PolicyRule,
  ): Promise<AccessResult<void>> {
    if (!validatorFor('policyRule')(rule)) {
      return fail('INVALID_REQUEST', 'policy rule fails contract validation');
    }
    await ensureTenant(tenantId);
    try {
      await pool.query(
        `INSERT INTO access.policy_versions (id, tenant_id, rule) VALUES ($1, $2, $3)`,
        [version, tenantId, JSON.stringify(rule)],
      );
    } catch (error) {
      if ((error as { code?: string }).code === '23505') {
        return fail(
          'IDEMPOTENCY_CONFLICT',
          `policy version ${version} already published and immutable`,
        );
      }
      throw error;
    }
    return { ok: true, value: undefined };
  }

  async function putCredentialRef(
    tenantId: TenantId,
    provider: string,
    envVar: string,
  ): Promise<AccessResult<void>> {
    if (!/^[A-Z][A-Z0-9_]{1,127}$/.test(envVar)) {
      return fail('INVALID_REQUEST', 'credential reference must name an env var, never a value');
    }
    await ensureTenant(tenantId);
    await pool.query(
      `INSERT INTO access.credential_refs (id, tenant_id, provider, env_var)
       VALUES ($1, $2, $3, $4)
       ON CONFLICT (id) DO UPDATE SET provider = EXCLUDED.provider, env_var = EXCLUDED.env_var`,
      [`cred_${tenantId}_${provider}`, tenantId, provider, envVar],
    );
    return { ok: true, value: undefined };
  }

  function resolveCredential(envVar: string): AccessResult<string> {
    const value = process.env[envVar];
    if (value === undefined || value === '') {
      return fail('INVALID_REQUEST', `secret ${envVar} is not configured`);
    }
    return { ok: true, value };
  }

  async function ensureQuotaWindow(
    tenantId: TenantId,
    windowStart: string,
    windowEnd: string,
    granted: number,
  ): Promise<void> {
    await ensureTenant(tenantId);
    await pool.query(
      `INSERT INTO access.quota_reservations (tenant_id, window_start, window_end, granted)
       VALUES ($1, $2, $3, $4)
       ON CONFLICT (tenant_id, window_start, window_end) DO NOTHING`,
      [tenantId, windowStart, windowEnd, granted],
    );
  }

  /**
   * Reserve quota atomically: one compare-and-swap statement admits exactly
   * the granted total under concurrency. Returns false when exhausted.
   */
  async function reserveQuota(
    tenantId: TenantId,
    windowStart: string,
    windowEnd: string,
    amount: number,
  ): Promise<boolean> {
    if (!Number.isInteger(amount) || amount <= 0) return false;
    const updated = await pool.query(
      `UPDATE access.quota_reservations SET used = used + $4
       WHERE tenant_id = $1 AND window_start = $2 AND window_end = $3
         AND used + $4 <= granted`,
      [tenantId, windowStart, windowEnd, amount],
    );
    return (updated.rowCount ?? 0) === 1;
  }

  return {
    ensureTenant,
    issueApiKey,
    issueScopedKey,
    listKeys,
    revokeKeyByPublicId,
    verifyApiKey,
    revokeApiKey,
    publishPolicy,
    getPolicy,
    latestPolicyVersion,
    listPolicyVersions,
    insertPolicyVersion,
    putCredentialRef,
    resolveCredential,
    ensureQuotaWindow,
    reserveQuota,
  };
}

export type AccessStore = ReturnType<typeof createAccessStore>;
