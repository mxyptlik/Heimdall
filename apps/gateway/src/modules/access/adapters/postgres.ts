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

function fail<T>(code: 'INVALID_REQUEST' | 'POLICY_DENIED', message: string): AccessResult<T> {
  return { ok: false, error: makeError(code, message) };
}

export interface ApiKey {
  readonly keyHash: string;
  readonly tenantId: TenantId;
  readonly name: string;
  readonly isAdmin: boolean;
}

export interface IssuedKey extends ApiKey {
  /** Plaintext secret, returned once at issuance and never stored. */
  readonly key: string;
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
    return { ok: true, value: { keyHash, tenantId, name, isAdmin, key } };
  }

  async function verifyApiKey(presented: string): Promise<AccessResult<ApiKey>> {
    // Indexed exact lookup on the digest: verification cost is constant in
    // the number of installed keys. The constant-time comparison stays as
    // defense in depth.
    const presentedHash = hashApiKey(presented);
    const rows = await pool.query(
      `SELECT key_hash, tenant_id, name, is_admin
       FROM access.gateway_api_keys WHERE key_hash = $1 AND revoked_at IS NULL`,
      [presentedHash],
    );
    const row = rows.rows[0] as
      | { key_hash: string; tenant_id: string; name: string; is_admin: boolean }
      | undefined;
    if (!row) return fail('POLICY_DENIED', 'unknown or revoked API key');
    const stored = Buffer.from(row.key_hash, 'utf8');
    const candidate = Buffer.from(presentedHash, 'utf8');
    if (stored.length !== candidate.length || !timingSafeEqual(stored, candidate)) {
      return fail('POLICY_DENIED', 'unknown or revoked API key');
    }
    return {
      ok: true,
      value: {
        keyHash: row.key_hash,
        tenantId: row.tenant_id as TenantId,
        name: row.name,
        isAdmin: row.is_admin,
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
        return fail('INVALID_REQUEST', `policy version ${version} already published and immutable`);
      }
      throw error;
    }
    return { ok: true, value: undefined };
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
    verifyApiKey,
    revokeApiKey,
    publishPolicy,
    getPolicy,
    latestPolicyVersion,
    putCredentialRef,
    resolveCredential,
    ensureQuotaWindow,
    reserveQuota,
  };
}

export type AccessStore = ReturnType<typeof createAccessStore>;
