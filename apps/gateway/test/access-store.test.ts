// T022 acceptance: tenant-scoped auth and policy storage; hashed keys with
// constant-time verification; immutable policy versions; secrets referenced
// by name and never leaked; platform denies surviving overrides; quotas safe
// under concurrency. Requires TEST_DATABASE_URL (disposable cluster).
import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import pg from 'pg';
import type { PolicyRule } from '@heimdall/contracts';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { resolvePolicy } from '../src/modules/access/public.js';
import { createAccessStore, hashApiKey } from '../src/modules/access/adapters/postgres.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

let pool: pg.Pool;

function baseRule(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'test-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

describePg('access storage', () => {
  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_access');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_access'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
  });

  it('issues, verifies, and revokes API keys without storing plaintext', async () => {
    const store = createAccessStore(pool);
    const issued = await store.issueApiKey('ten_keys000001', 'ci-key', false);
    expect(issued.ok).toBe(true);
    if (!issued.ok) return;
    expect(issued.value.key.startsWith('hmk_')).toBe(true);

    const verified = await store.verifyApiKey(issued.value.key);
    expect(verified.ok).toBe(true);
    if (!verified.ok) return;
    expect(verified.value.tenantId).toBe('ten_keys000001');
    expect(verified.value.isAdmin).toBe(false);

    const rows = await pool.query('SELECT key_hash FROM access.gateway_api_keys');
    const stored = (rows.rows[0] as { key_hash: string }).key_hash;
    expect(stored).toBe(hashApiKey(issued.value.key));
    expect(stored).not.toContain(issued.value.key);
    expect(stored).toMatch(/^[0-9a-f]{64}$/);

    expect((await store.verifyApiKey('hmk_wrong')).ok).toBe(false);
    await store.revokeApiKey(issued.value.keyHash);
    expect((await store.verifyApiKey(issued.value.key)).ok).toBe(false);
  });

  it('publishes immutable policy versions per tenant', async () => {
    const store = createAccessStore(pool);
    expect(
      (await store.publishPolicy('ten_pol00000001', 'pol_version0001', baseRule(), true)).ok,
    ).toBe(true);
    expect(await store.getPolicy('ten_pol00000001', 'pol_version00001')).toBeNull();
    const reread = await store.getPolicy('ten_pol00000001', 'pol_version0001');
    expect(reread).toEqual(baseRule());
    expect(await store.latestPolicyVersion('ten_pol00000001')).toBe('pol_version0001');

    const duplicate = await store.publishPolicy(
      'ten_pol00000001',
      'pol_version0001',
      baseRule(),
      true,
    );
    expect(duplicate.ok).toBe(false);

    const otherTenant = await store.getPolicy('ten_other0000001', 'pol_version0001');
    expect(otherTenant).toBeNull();
  });

  it('keeps policy publication behind admin keys with contract validation', async () => {
    const store = createAccessStore(pool);
    const denied = await store.publishPolicy(
      'ten_adm00000001',
      'pol_version0001',
      baseRule(),
      false,
    );
    expect(denied.ok).toBe(false);
    if (denied.ok) return;
    expect(denied.error.code).toBe('POLICY_DENIED');

    const invalid = structuredClone(baseRule()) as unknown as Record<string, unknown>;
    delete invalid['classifierEgress'];
    const malformed = await store.publishPolicy(
      'ten_adm00000001',
      'pol_version0001',
      invalid as unknown as PolicyRule,
      true,
    );
    expect(malformed.ok).toBe(false);
  });

  it('lets platform denies survive tenant overrides from stored rules', async () => {
    const store = createAccessStore(pool);
    const platform = { ...baseRule(), allowlist: ['cand_aaaa0001'] };
    await store.publishPolicy('ten_plat0000001', 'pol_platform0001', platform, true);
    const stored = await store.getPolicy('ten_plat0000001', 'pol_platform0001');
    expect(stored).not.toBeNull();
    if (!stored) return;
    const resolved = resolvePolicy({
      platform: stored,
      platformVersion: 'pol_platform0001',
      tenant: {
        version: 'pol_tenant00001',
        override: { allowlist: ['cand_aaaa0001', 'cand_bbbb0002'] },
      },
      authenticatedTenant: 'ten_plat0000001',
    });
    expect(resolved.ok).toBe(false);
  });

  it('references secrets by name and never leaks values', async () => {
    const store = createAccessStore(pool);
    process.env['HEIMDALL_TEST_SECRET_X'] = 'super-secret-value';
    try {
      expect(
        (await store.putCredentialRef('ten_sec000000001', 'openrouter', 'HEIMDALL_TEST_SECRET_X'))
          .ok,
      ).toBe(true);
      const resolved = store.resolveCredential('HEIMDALL_TEST_SECRET_X');
      expect(resolved.ok).toBe(true);
      if (!resolved.ok) return;
      expect(resolved.value).toBe('super-secret-value');

      const missing = store.resolveCredential('HEIMDALL_TEST_SECRET_MISSING');
      expect(missing.ok).toBe(false);
      if (missing.ok) return;
      expect(missing.error.message).toContain('HEIMDALL_TEST_SECRET_MISSING');
      expect(missing.error.message).not.toContain('super-secret-value');

      const rows = await pool.query('SELECT env_var FROM access.credential_refs');
      expect(JSON.stringify(rows.rows)).not.toContain('super-secret-value');
    } finally {
      delete process.env['HEIMDALL_TEST_SECRET_X'];
    }
  });

  it('reserves quotas atomically under concurrency', async () => {
    const store = createAccessStore(pool);
    await store.ensureQuotaWindow(
      'ten_quo000000001',
      '2026-09-22T00:00:00Z',
      '2026-09-23T00:00:00Z',
      5,
    );
    const results = await Promise.all(
      Array.from({ length: 8 }, () =>
        store.reserveQuota('ten_quo000000001', '2026-09-22T00:00:00Z', '2026-09-23T00:00:00Z', 1),
      ),
    );
    expect(results.filter(Boolean)).toHaveLength(5);
    const used = await pool.query('SELECT used FROM access.quota_reservations');
    expect((used.rows[0] as { used: string }).used).toBe('5');
  });
});
