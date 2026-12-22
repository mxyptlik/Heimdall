// T020 acceptance: fresh migration and re-runs succeed in disposable
// PostgreSQL; duplicate idempotency claims and invalid foreign ownership
// fail; transactions roll back; migrations stay forward-only; concurrent
// migrators serialize; the application role is least-privilege.
// Requires TEST_DATABASE_URL (disposable cluster, never production).
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import pg from 'pg';
import { checkDatabaseReady, createPool, withTransaction } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

let pool: pg.Pool;

async function truncateOwned(): Promise<void> {
  await truncateAll(pool);
}

describePg('postgresql migrations', () => {
  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_migrations');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_migrations'), 4);
    const ready = await checkDatabaseReady(pool);
    expect(ready.ok).toBe(true);
    await migrateDatabase(pool, MIGRATIONS_DIR);
    const versions = await pool.query('SELECT version FROM public.schema_migrations');
    expect(versions.rows.map((row: { version: string }) => row.version)).toContain('0001_init');
  }, 60000);

  beforeEach(async () => {
    await truncateOwned();
  });

  it('is idempotent across re-runs and concurrent migrators', async () => {
    expect(await migrateDatabase(pool, MIGRATIONS_DIR)).toEqual([]);
    const [first, second] = await Promise.all([
      migrateDatabase(pool, MIGRATIONS_DIR),
      migrateDatabase(pool, MIGRATIONS_DIR),
    ]);
    expect(first).toEqual([]);
    expect(second).toEqual([]);
    const tables = await pool.query(
      `SELECT count(*)::int AS n FROM information_schema.tables
       WHERE table_schema IN ('access','catalog','routing','invocation','feedback','support')`,
    );
    expect((tables.rows[0] as { n: number }).n).toBeGreaterThanOrEqual(15);
  });

  it('walks the full durable chain across module schemas', async () => {
    await pool.query(`INSERT INTO access.tenants (id) VALUES ('ten_chain00001')`);
    await pool.query(
      `INSERT INTO catalog.candidates (id, provider_family, model) VALUES ('cand_chain0001', 'synthetic-local', '{}')`,
    );
    await pool.query(
      `INSERT INTO routing.decision_metadata (id, tenant_id, candidate_id, request_digest, policy_version)
       VALUES ('dec_chain00001', 'ten_chain00001', 'cand_chain0001', 'abc', 'pol_chain00001')`,
    );
    await pool.query(
      `INSERT INTO invocation.invocation_claims (tenant_id, endpoint, idempotency_key, decision_id)
       VALUES ('ten_chain00001', '/v1/invocations', 'key-1', 'dec_chain00001')`,
    );
    await pool.query(
      `INSERT INTO invocation.attempts (id, claim_id, ordinal, state)
       VALUES ('att_chain00001', (SELECT id FROM invocation.invocation_claims WHERE idempotency_key = 'key-1'), 0, 'completed')`,
    );
    await pool.query(
      `INSERT INTO invocation.usage_ledger (attempt_id, usage, certainty)
       VALUES ('att_chain00001', '{"inputTokens": 10}', 'completed')`,
    );
    await pool.query(
      `INSERT INTO feedback.outcome_events (event_key, decision_id, label, payload)
       VALUES ('evt-1', 'dec_chain00001', 'passed-tests', '{}')`,
    );
    const count = await pool.query('SELECT count(*)::int AS n FROM invocation.usage_ledger');
    expect((count.rows[0] as { n: number }).n).toBe(1);
  });

  it('rejects duplicate idempotency claims without a second dispatch', async () => {
    await pool.query(`INSERT INTO access.tenants (id) VALUES ('ten_dup00000001')`);
    await pool.query(
      `INSERT INTO invocation.invocation_claims (tenant_id, endpoint, idempotency_key)
       VALUES ('ten_dup00000001', '/v1/invocations', 'dup-key')`,
    );
    await expect(
      pool.query(
        `INSERT INTO invocation.invocation_claims (tenant_id, endpoint, idempotency_key)
         VALUES ('ten_dup00000001', '/v1/invocations', 'dup-key')`,
      ),
    ).rejects.toMatchObject({ code: '23505' });
    const count = await pool.query(
      `SELECT count(*)::int AS n FROM invocation.invocation_claims WHERE idempotency_key = 'dup-key'`,
    );
    expect((count.rows[0] as { n: number }).n).toBe(1);
  });

  it('fails invalid foreign ownership instead of accepting orphans', async () => {
    await expect(
      pool.query(
        `INSERT INTO invocation.attempts (id, claim_id, ordinal, state)
         VALUES ('att_orphan0001', 999999, 0, 'completed')`,
      ),
    ).rejects.toMatchObject({ code: '23503' });
  });

  it('rolls back failed transactions atomically', async () => {
    await pool.query(`INSERT INTO access.tenants (id) VALUES ('ten_tx000000001')`);
    await expect(
      withTransaction(pool, async (client) => {
        await client.query(`INSERT INTO access.tenants (id) VALUES ('ten_tx000000002')`);
        await client.query('INSERT INTO access.tenants (id) VALUES (NULL)');
      }),
    ).rejects.toThrow();
    const count = await pool.query(
      `SELECT count(*)::int AS n FROM access.tenants WHERE id = 'ten_tx000000002'`,
    );
    expect((count.rows[0] as { n: number }).n).toBe(0);
  });

  it('upgrades a previous schema version in order', async () => {
    const fs = await import('node:fs');
    const os = await import('node:os');
    const onlyV1 = fs.mkdtempSync(join(os.tmpdir(), 'heimdall-mig-v1-'));
    fs.copyFileSync(join(MIGRATIONS_DIR, '0001_init.sql'), join(onlyV1, '0001_init.sql'));
    await migrateDatabase(pool, onlyV1);
    await migrateDatabase(pool, MIGRATIONS_DIR);
    const versions = await pool.query(
      'SELECT version FROM public.schema_migrations ORDER BY version',
    );
    const names = versions.rows.map((row: { version: string }) => row.version);
    expect(names.slice(0, 2)).toEqual(['0001_init', '0002_tenant_history']);
    const indexes = await pool.query(
      `SELECT indexname FROM pg_indexes WHERE schemaname = 'routing' AND indexname = 'decision_metadata_tenant_created_idx'`,
    );
    expect(indexes.rowCount).toBe(1);
    fs.rmSync(onlyV1, { recursive: true, force: true });
  });

  it('reconciles duplicate quota windows on upgrade', async () => {
    const fs = await import('node:fs');
    const os = await import('node:os');
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    const upgradeDb = 'heimdall_test_quota_upgrade';
    try {
      await recreateDatabase(adminPool, upgradeDb);
    } finally {
      await adminPool.end();
    }
    const upgradePool = createPool(databaseUrlFor(DB_URL as string, upgradeDb), 2);
    try {
      const onlyOld = fs.mkdtempSync(join(os.tmpdir(), 'heimdall-mig-old-'));
      for (const file of [
        '0001_init.sql',
        '0002_tenant_history.sql',
        '0003_api_keys.sql',
        '0004_refresh_leases.sql',
        '0005_invocation_replay.sql',
      ]) {
        fs.copyFileSync(join(MIGRATIONS_DIR, file), join(onlyOld, file));
      }
      await migrateDatabase(upgradePool, onlyOld);
      await upgradePool.query(`INSERT INTO access.tenants (id) VALUES ('ten_dupwin00001')`);
      await upgradePool.query(
        `INSERT INTO access.quota_reservations (tenant_id, window_start, window_end, granted, used)
         VALUES ('ten_dupwin00001', '2026-09-22T00:00:00Z', '2026-09-23T00:00:00Z', 5, 2),
                ('ten_dupwin00001', '2026-09-22T00:00:00Z', '2026-09-23T00:00:00Z', 8, 3)`,
      );
      await migrateDatabase(upgradePool, MIGRATIONS_DIR);
      const rows = await upgradePool.query(
        `SELECT granted, used FROM access.quota_reservations WHERE tenant_id = 'ten_dupwin00001'`,
      );
      expect(rows.rows).toHaveLength(1);
      expect(rows.rows[0]).toMatchObject({ granted: '8', used: '5' });
      fs.rmSync(onlyOld, { recursive: true, force: true });
    } finally {
      await upgradePool.end();
    }
  }, 60000);

  it('keeps migrations forward-only with no destructive statements', () => {
    const files = readdirSync(MIGRATIONS_DIR).filter((f) => f.endsWith('.sql'));
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      const sql = readFileSync(join(MIGRATIONS_DIR, file), 'utf8')
        .split('\n')
        .filter((line) => !line.trimStart().startsWith('--'))
        .join('\n');
      expect(sql).not.toMatch(/\bDROP\s+(TABLE|COLUMN|SCHEMA)\b/i);
      expect(sql).not.toMatch(/\bTRUNCATE\b/i);
    }
  });

  it('uses only valid GRANT/REVOKE direction keywords', () => {
    // A real defect this guards against: `REVOKE ... TO role` is a syntax error
    // that only surfaces when a database runs the migration, so it poisoned every
    // suite at once. GRANT takes TO; REVOKE takes FROM. Check it statically.
    const files = readdirSync(MIGRATIONS_DIR).filter((f) => f.endsWith('.sql'));
    for (const file of files) {
      const sql = readFileSync(join(MIGRATIONS_DIR, file), 'utf8')
        .split('\n')
        .filter((line) => !line.trimStart().startsWith('--'))
        .join('\n');
      expect(sql, `${file}: REVOKE must use FROM`).not.toMatch(/\bREVOKE\b[^;]*\bTO\b/i);
      expect(sql, `${file}: GRANT must use TO`).not.toMatch(/\bGRANT\b[^;]*\bFROM\b/i);
    }
  });

  it('creates any schema it references before using it', () => {
    // A recurring defect (billing 0015, connections 0018): a migration created
    // tables in a new schema without `CREATE SCHEMA`, which only fails at apply
    // time. Every schema a migration names in a qualified object must be created
    // in that same file or an earlier one.
    const SYSTEM_SCHEMAS = new Set(['public', 'pg_catalog', 'information_schema']);
    const files = readdirSync(MIGRATIONS_DIR)
      .filter((f) => f.endsWith('.sql'))
      .sort();
    const created = new Set(SYSTEM_SCHEMAS);
    for (const file of files) {
      const sql = readFileSync(join(MIGRATIONS_DIR, file), 'utf8')
        .split('\n')
        .filter((line) => !line.trimStart().startsWith('--'))
        .join('\n');
      for (const match of sql.matchAll(
        /CREATE\s+SCHEMA\s+(?:IF\s+NOT\s+EXISTS\s+)?"?([a-z_][a-z0-9_]*)"?/gi,
      )) {
        created.add((match[1] as string).toLowerCase());
      }
      for (const match of sql.matchAll(
        /\b(?:FROM|INTO|UPDATE|TABLE|ON)\s+"?([a-z_][a-z0-9_]*)"?\./gi,
      )) {
        const schema = (match[1] as string).toLowerCase();
        if (SYSTEM_SCHEMAS.has(schema)) continue;
        expect(
          created.has(schema),
          `${file}: references schema "${schema}" before it is created`,
        ).toBe(true);
      }
    }
  });

  it('grants the application role least privilege without delete rights', async () => {
    const role = await pool.query(`SELECT 1 FROM pg_roles WHERE rolname = 'heimdall_app'`);
    expect(role.rowCount).toBe(1);
    const privilege = async (table: string, grant: string): Promise<boolean> => {
      const rows = await pool.query(`SELECT has_table_privilege('heimdall_app', $1, $2) AS ok`, [
        table,
        grant,
      ]);
      return (rows.rows[0] as { ok: boolean }).ok;
    };
    expect(await privilege('invocation.invocation_claims', 'INSERT')).toBe(true);
    expect(await privilege('invocation.invocation_claims', 'DELETE')).toBe(false);
    // Append-only and immutable records accept no updates.
    for (const table of [
      'invocation.attempts',
      'invocation.usage_ledger',
      'catalog.profile_revisions',
      'access.policy_versions',
    ]) {
      expect(await privilege(table, 'UPDATE')).toBe(false);
    }
    // Mutable workflow state keeps scoped updates.
    for (const table of [
      'invocation.invocation_claims',
      'invocation.budget_reservations',
      'catalog.snapshots',
      'access.gateway_api_keys',
      'feedback.outcome_events',
    ]) {
      expect(await privilege(table, 'UPDATE')).toBe(true);
    }
  });
});
