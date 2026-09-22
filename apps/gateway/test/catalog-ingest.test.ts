// T032 real profile ingestion. Proves dry-run, diff/revision, evidence, and no fabricated scores.

import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import {
  fetchOpenRouterModels,
  ingestCatalog,
  mapOpenRouterToProfile,
} from '../src/modules/catalog/public.js';
import { createCatalogStore, publishStagedCatalog } from '../src/modules/catalog/public.js';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFileSync } from 'node:fs';
import type { CandidateProfile } from '@heimdall/contracts';
import pg from 'pg';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

function fakeFetch(models: unknown[]): typeof fetch {
  return (async () =>
    new Response(JSON.stringify({ data: models }), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    })) as unknown as typeof fetch;
}

function openRouterSample(): unknown[] {
  return [
    {
      id: 'openai/gpt-4o-mini',
      pricing: { prompt: '0.15', completion: '0.60' },
      context_length: 128000,
      architecture: { modality: 'text' },
    },
    {
      id: 'anthropic/claude-3-haiku',
      pricing: { prompt: '0.25', completion: '1.25' },
      context_length: 200000,
      architecture: { modality: 'text' },
    },
    {
      id: 'google/gemini-flash',
      pricing: { prompt: '0.10', completion: '0.40' },
      context_length: 1000000,
      architecture: { modality: 'text+image' },
    },
  ];
}

describe('catalog ingest', () => {
  it('maps OpenRouter models to CandidateProfile with evidence and unknown quality', async () => {
    const profile = mapOpenRouterToProfile(openRouterSample()[0] as never, '2026-09-22T00:00:00Z');
    expect(profile).toBeDefined();
    if (!profile) return;
    expect(profile.fixture).toBe(false);
    expect(profile.evidence.length).toBeGreaterThan(0);
    // Hard fields have evidence or remain unknown (modality text is verified, others unknown)
    expect(profile.modalities.text).toBe('verified');
    expect(['unknown', 'verified', 'unsupported']).toContain(profile.modalities.image);
    // Prices are present with USD
    expect(profile.prices.input.currency).toBe('USD');
    // No fabricated quality score - quality is unknown until evaluated (not in profile)
    expect(
      (profile as unknown as { qualityLowerBound?: string }).qualityLowerBound,
    ).toBeUndefined();
  });

  it('fetches via fake transport and produces reviewable diff and immutable revision', async () => {
    const models = openRouterSample();
    const fetched = await fetchOpenRouterModels(fakeFetch(models));
    expect(fetched).toHaveLength(3);
    // Simulate two ingests with same sourceVersion -> same revision
    const fakeStore = {
      getActiveSnapshot: async () => null,
      stageRevision: async () => ({ ok: true, value: undefined }),
      latestStagedRecords: async () => [],
    } as never;
    const first = await ingestCatalog({
      fetchImpl: fakeFetch(models),
      observedAt: '2026-09-22T00:00:00Z',
      dryRun: true,
      catalogStore: fakeStore,
      sourceVersion: 'openrouter@v1',
      maxCandidates: 2,
    });
    const second = await ingestCatalog({
      fetchImpl: fakeFetch(models),
      observedAt: '2026-09-22T00:00:00Z',
      dryRun: true,
      catalogStore: fakeStore,
      sourceVersion: 'openrouter@v1',
      maxCandidates: 2,
    });
    expect(first.revision).toBe(second.revision);
    expect(first.diff).toBe(second.diff);
    expect(first.diff).toContain('openrouter@v1');
    // Different sourceVersion -> different revision
    const changed = await ingestCatalog({
      fetchImpl: fakeFetch(models),
      observedAt: '2026-09-22T00:00:00Z',
      dryRun: true,
      catalogStore: fakeStore,
      sourceVersion: 'openrouter@v2',
      maxCandidates: 2,
    });
    expect(changed.revision).not.toBe(first.revision);
  });

  it('records actual candidate list and reasons', async () => {
    const models = openRouterSample();
    const fakeStore = {
      getActiveSnapshot: async () => null,
      stageRevision: async () => ({ ok: true, value: undefined }),
    } as never;
    const result = await ingestCatalog({
      fetchImpl: fakeFetch(models),
      observedAt: '2026-09-22T00:00:00Z',
      dryRun: true,
      catalogStore: fakeStore,
      maxCandidates: 2,
    });
    expect(result.profiles).toHaveLength(2);
    expect(result.profiles[0]?.candidateId).toMatch(/^cand_/);
    expect(result.profiles.every((p) => p.fixture === false)).toBe(true);
    // All hard fields have evidence or unknown - check a few
    for (const profile of result.profiles) {
      expect(profile.evidence.length).toBeGreaterThan(0);
      expect(
        profile.evidence.every(
          (e) => e.kind === 'declared' || e.kind === 'measured' || e.kind === 'fixture',
        ),
      ).toBe(true);
    }
  });

  describePg('dry-run does not change active catalog', () => {
    let pool: pg.Pool;
    beforeAll(async () => {
      const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
      try {
        await recreateDatabase(adminPool, 'heimdall_test_ingest');
      } finally {
        await adminPool.end();
      }
      pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_ingest'), 8);
      await migrateDatabase(pool, MIGRATIONS_DIR);
    }, 60000);

    beforeEach(async () => {
      await truncateAll(pool);
      const catalog = createCatalogStore(pool);
      const fixture = JSON.parse(
        readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
      ) as { records: CandidateProfile[] };
      const published = await publishStagedCatalog(catalog, fixture.records, {
        snapshotId: 'rev_snapshot000001',
        allowFixture: true,
        createdAt: '2026-09-22T00:00:00Z',
      });
      if (!published.ok) throw new Error('fixture publish failed');
    });

    it('dryRun true leaves active catalog unchanged', async () => {
      const catalog = createCatalogStore(pool);
      const before = await catalog.getActiveSnapshot();
      expect(before?.revision).toBe('rev_snapshot000001');
      const result = await ingestCatalog({
        fetchImpl: fakeFetch(openRouterSample()),
        observedAt: '2026-09-22T01:00:00Z',
        dryRun: true,
        catalogStore: catalog,
        maxCandidates: 2,
      });
      expect(result.dryRun).toBe(true);
      expect(result.profiles.length).toBeGreaterThan(0);
      const after = await catalog.getActiveSnapshot();
      expect(after?.revision).toBe('rev_snapshot000001');
      expect(after?.records.length).toBe(3); // still synthetic
    });
  });
});
