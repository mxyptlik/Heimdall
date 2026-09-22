// T021 acceptance: one complete revision visible at a time; failed publishes
// preserve the active snapshot; concurrent publishers cannot corrupt the
// pointer; stale fields block eligibility downstream; rollback reproduces
// prior metadata; leases serialize refresh jobs; fixtures need opt-in.
// Requires TEST_DATABASE_URL (disposable cluster).
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import pg from 'pg';
import type { CandidateProfile } from '@heimdall/contracts';
import { validatorFor } from '@heimdall/contracts';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import { filterEligible } from '../src/modules/selection/public.js';
import {
  createCatalogStore,
  publishStagedCatalog,
  snapshotBlockedCandidates,
  snapshotUsable,
} from '../src/modules/catalog/application/publish.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const NOW_MS = Date.parse('2026-10-01T00:00:00Z');

let pool: pg.Pool;

function loadFixture(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}

async function truncateCatalog(): Promise<void> {
  await truncateAll(pool);
}

describePg('catalog publication', () => {
  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_catalog');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_catalog'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateCatalog();
  });

  it('publishes one complete revision for readers', async () => {
    const store = createCatalogStore(pool);
    for (const record of loadFixture()) {
      expect((await store.stageRevision(record)).ok).toBe(true);
    }
    const published = await publishStagedCatalog(store, loadFixture(), {
      snapshotId: 'rev_snapshot0001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });
    expect(published.ok).toBe(true);
    if (!published.ok) return;
    const active = await store.getActiveSnapshot();
    expect(active).toEqual(published.value);
    expect(active?.records).toHaveLength(3);
    const validate = validatorFor('candidateProfile');
    for (const record of active?.records ?? []) {
      expect(validate(record)).toBe(true);
    }
  });

  it('preserves the active snapshot when a conflicting publish fails', async () => {
    const store = createCatalogStore(pool);
    const first = await publishStagedCatalog(store, loadFixture(), {
      snapshotId: 'rev_snapshot0001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });
    expect(first.ok).toBe(true);

    const conflicted = loadFixture();
    const alpha = conflicted.find((r) => r.candidateId === 'cand_synthalpha01');
    if (!alpha) throw new Error('fixture changed');
    alpha.prices.input.perMillionUnits = '999.99';
    const failed = await publishStagedCatalog(store, conflicted, {
      snapshotId: 'rev_snapshot0002',
      allowFixture: true,
      createdAt: '2026-09-23T00:00:00Z',
    });
    expect(failed.ok).toBe(false);
    if (failed.ok) return;
    expect(failed.error.code).toBe('POLICY_DENIED');
    expect(failed.error.message).toContain('quarantined');

    const active = await store.getActiveSnapshot();
    expect(active?.revision).toBe('rev_snapshot0001');
  });

  it('promotes conflicting revisions only with reviewed approval', async () => {
    const store = createCatalogStore(pool);
    const first = await publishStagedCatalog(store, loadFixture(), {
      snapshotId: 'rev_snapshot0001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });
    expect(first.ok).toBe(true);

    const conflicted = loadFixture();
    const alpha = conflicted.find((r) => r.candidateId === 'cand_synthalpha01');
    if (!alpha) throw new Error('fixture changed');
    alpha.prices.input.perMillionUnits = '999.99';
    const promoted = await publishStagedCatalog(store, conflicted, {
      snapshotId: 'rev_snapshot0002',
      allowFixture: true,
      createdAt: '2026-09-23T00:00:00Z',
      approvals: [
        {
          revision: alpha.revision,
          approvedAt: '2026-09-23T00:00:00Z',
          reason: 'verified provider price change',
        },
      ],
    });
    expect(promoted.ok).toBe(true);
    if (!promoted.ok) return;
    expect(promoted.value.approvals).toHaveLength(1);
    expect((await store.getActiveSnapshot())?.revision).toBe('rev_snapshot0002');

    const bare = await publishStagedCatalog(store, conflicted, {
      snapshotId: 'rev_snapshot0003',
      allowFixture: true,
      createdAt: '2026-09-23T00:00:00Z',
      approvals: [{ revision: alpha.revision, approvedAt: '2026-09-23T00:00:00Z', reason: '' }],
    });
    expect(bare.ok).toBe(false);
  });

  it('rejects same-revision collisions instead of mixing rows', async () => {
    const store = createCatalogStore(pool);
    const records = loadFixture();
    const alpha = records.find((r) => r.candidateId === 'cand_synthalpha01');
    if (!alpha) throw new Error('fixture changed');
    expect((await store.stageRevision(alpha)).ok).toBe(true);
    const altered = structuredClone(alpha);
    altered.model.resolvedRevision = 'different-revision-same-id';
    const collision = await store.stageRevision(altered);
    expect(collision.ok).toBe(false);
    const staged = await store.latestStagedRecords();
    expect(staged.filter((r) => r.candidateId === alpha.candidateId)).toHaveLength(1);
  });

  it('bars fixtures without explicit opt-in', async () => {
    const store = createCatalogStore(pool);
    const result = await publishStagedCatalog(store, loadFixture(), {
      snapshotId: 'rev_snapshot0001',
      allowFixture: false,
      createdAt: '2026-09-22T00:00:00Z',
    });
    expect(result.ok).toBe(false);
    expect(await store.getActiveSnapshot()).toBeNull();
  });

  it('rolls back to prior metadata byte-for-byte', async () => {
    const store = createCatalogStore(pool);
    const v1 = loadFixture();
    expect(
      (
        await publishStagedCatalog(store, v1, {
          snapshotId: 'rev_snapshot0001',
          allowFixture: true,
          createdAt: '2026-09-22T00:00:00Z',
        })
      ).ok,
    ).toBe(true);

    const v2 = loadFixture();
    const alpha = v2.find((r) => r.candidateId === 'cand_synthalpha01');
    if (!alpha) throw new Error('fixture changed');
    alpha.model.resolvedRevision = 'synth-code-1a-rev-8';
    expect(
      (
        await publishStagedCatalog(store, v2, {
          snapshotId: 'rev_snapshot0002',
          allowFixture: true,
          createdAt: '2026-09-23T00:00:00Z',
        })
      ).ok,
    ).toBe(true);
    expect((await store.getActiveSnapshot())?.revision).toBe('rev_snapshot0002');

    const rolled = await store.rollbackSnapshot('rev_snapshot0001');
    expect(rolled.ok).toBe(true);
    if (!rolled.ok) return;
    expect(rolled.value.records).toEqual(v1);
    expect((await store.getActiveSnapshot())?.revision).toBe('rev_snapshot0001');
  });

  it('keeps concurrent publishers from corrupting the pointer', async () => {
    const store = createCatalogStore(pool);
    const base = loadFixture();
    const variantA = structuredClone(base);
    const variantB = structuredClone(base);
    const alphaA = variantA.find((r) => r.candidateId === 'cand_synthalpha01');
    const alphaB = variantB.find((r) => r.candidateId === 'cand_synthbeta002');
    if (!alphaA || !alphaB) throw new Error('fixture changed');
    alphaA.model.resolvedRevision = 'synth-code-1a-rev-A';
    alphaB.model.resolvedRevision = 'synth-code-2b-rev-B';

    const [first, second] = await Promise.all([
      publishStagedCatalog(store, variantA, {
        snapshotId: 'rev_snapshot000a',
        allowFixture: true,
        createdAt: '2026-09-22T00:00:00Z',
      }),
      publishStagedCatalog(store, variantB, {
        snapshotId: 'rev_snapshot000b',
        allowFixture: true,
        createdAt: '2026-09-22T00:00:00Z',
      }),
    ]);
    expect(first.ok).toBe(true);
    expect(second.ok).toBe(true);
    const active = await store.getActiveSnapshot();
    expect(['rev_snapshot000a', 'rev_snapshot000b']).toContain(active?.revision);
    expect(active?.records).toHaveLength(3);
    const rows = await pool.query('SELECT count(*)::int AS n FROM catalog.snapshots');
    expect((rows.rows[0] as { n: number }).n).toBe(2);
  });

  it('serializes refresh jobs through expiring leases', async () => {
    const store = createCatalogStore(pool);
    expect(await store.acquireRefreshLease('catalog-refresh', 'worker-a', 60000, NOW_MS)).toBe(
      true,
    );
    expect(await store.acquireRefreshLease('catalog-refresh', 'worker-b', 60000, NOW_MS)).toBe(
      false,
    );
    // Same owner may extend its own lease.
    expect(await store.acquireRefreshLease('catalog-refresh', 'worker-a', 60000, NOW_MS)).toBe(
      true,
    );
    await store.releaseRefreshLease('catalog-refresh', 'worker-a');
    expect(await store.acquireRefreshLease('catalog-refresh', 'worker-b', 60000, NOW_MS)).toBe(
      true,
    );
    expect(await store.acquireRefreshLease('', 'worker-b', 60000, NOW_MS)).toBe(false);
  });

  it('reports stale snapshot fields that stop eligibility downstream', async () => {
    const records = loadFixture();
    for (const record of records) {
      for (const entry of record.evidence) entry.expiresAt = '2026-01-01T00:00:00Z';
    }
    expect(
      snapshotBlockedCandidates(
        { revision: 'rev_snapshot0001', records, createdAt: '2026-09-22T00:00:00Z' },
        NOW_MS,
      ),
    ).toHaveLength(3);
    expect(
      snapshotUsable(
        { revision: 'rev_snapshot0001', records, createdAt: '2026-09-22T00:00:00Z' },
        NOW_MS,
        1000,
      ),
    ).toBe(false);
    expect(
      snapshotUsable(
        { revision: 'rev_snapshot0001', records, createdAt: '2026-10-01T00:00:00Z' },
        NOW_MS,
        3600000,
      ),
    ).toBe(true);

    const alpha = records.find((r) => r.candidateId === 'cand_synthalpha01');
    if (!alpha) throw new Error('fixture changed');
    const verdicts = filterEligible({
      request: {
        applicationProfile: 'chat',
        policyRef: 'pol_test000001',
        messages: [{ role: 'user', content: [{ type: 'text', text: 'hi' }] }],
      },
      candidates: [alpha],
      policy: {
        allowlist: [],
        quality: { reference: 'test-baseline', maxRegression: '0.05' },
        latency: { maxP99Ms: 30000 },
        reliability: { minSuccessRate: '0.99' },
        riskMinimum: 'standard',
        egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
        classifierEgress: {
          regions: ['synthetic-region-1'],
          providers: ['synthetic-hosted-alpha'],
        },
        budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
      },
      tokenNeeds: { inputTokens: 100, toolSchemaTokens: 0, requiredOutputTokens: 100 },
      measurements: {
        cand_synthalpha01: { qualityLowerBound: '0.9', successRate: '0.999', p99Ms: 100 },
      },
      nowMs: NOW_MS,
    });
    expect(verdicts[0]?.rejections).toContain('evidence_stale');
  });
});
