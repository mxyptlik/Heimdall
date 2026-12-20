// T032 real profile ingestion. Proves dry-run, diff/revision, evidence, and no fabricated scores.

import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import {
  candidateIdFor,
  explainOpenRouterMapping,
  fetchOpenRouterModels,
  ingestCatalog,
  mapOpenRouterToProfile,
  perTokenToPerMillion,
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
  // OpenRouter reports prices PER TOKEN; these mirror the real response shape.
  return [
    {
      id: 'openai/gpt-4o-mini',
      canonical_slug: 'openai/gpt-4o-mini-2024-07-18',
      pricing: { prompt: '0.00000015', completion: '0.0000006', input_cache_read: '0.000000075' },
      context_length: 128000,
      architecture: { input_modalities: ['text', 'image', 'file'], output_modalities: ['text'] },
      supported_parameters: ['tools', 'tool_choice', 'structured_outputs', 'max_tokens'],
      top_provider: { context_length: 128000, max_completion_tokens: 16384 },
    },
    {
      id: 'anthropic/claude-3-haiku',
      canonical_slug: 'anthropic/claude-3-haiku',
      pricing: { prompt: '0.00000025', completion: '0.00000125' },
      context_length: 200000,
      architecture: { input_modalities: ['text', 'image'], output_modalities: ['text'] },
      supported_parameters: ['tools', 'max_tokens'],
      top_provider: { context_length: 200000, max_completion_tokens: 4096 },
    },
    {
      id: 'google/gemini-flash',
      canonical_slug: 'google/gemini-flash-001',
      pricing: { prompt: '0.0000001', completion: '0.0000004' },
      context_length: 1000000,
      architecture: { input_modalities: ['text', 'image'], output_modalities: ['text'] },
      supported_parameters: ['max_tokens'],
      top_provider: { context_length: 1000000, max_completion_tokens: 8192 },
    },
  ];
}

const fakeStore = {
  getActiveSnapshot: async () => null,
  stageRevision: async () => ({ ok: true, value: undefined }),
  latestStagedRecords: async () => [],
} as never;

describe('price conversion', () => {
  it('converts per-token decimals to exact per-million strings', () => {
    expect(perTokenToPerMillion('0.000002')).toBe('2');
    expect(perTokenToPerMillion('0.00000015')).toBe('0.15');
    expect(perTokenToPerMillion('0.0000000697')).toBe('0.0697');
    expect(perTokenToPerMillion('0')).toBe('0');
    expect(perTokenToPerMillion('1.5')).toBe('1500000');
  });

  it('rounds up beyond nine fraction digits so a price is never understated', () => {
    // 0.0000000416666666666667 per token = 0.0416666666666667 per million
    expect(perTokenToPerMillion('0.0000000416666666666667')).toBe('0.041666667');
  });

  it('treats missing, negative and malformed prices as unpriceable, never free', () => {
    expect(perTokenToPerMillion(undefined)).toBeUndefined();
    expect(perTokenToPerMillion('-1')).toBeUndefined();
    expect(perTokenToPerMillion('abc')).toBeUndefined();
  });
});

describe('candidate identity', () => {
  it('keeps long and similar IDs distinct and valid', () => {
    const a = candidateIdFor('vendor/model-name-with-a-very-long-suffix-that-goes-on-and-on-v1');
    const b = candidateIdFor('vendor/model-name-with-a-very-long-suffix-that-goes-on-and-on-v2');
    const c = candidateIdFor('a/b-c');
    const d = candidateIdFor('a/b_c');
    expect(a).not.toBe(b);
    expect(c).not.toBe(d);
    for (const value of [a, b, c, d]) expect(value).toMatch(/^cand_[A-Za-z0-9_-]{8,96}$/);
    expect(candidateIdFor('a/b-c')).toBe(c); // stable
  });
});

describe('catalog ingest', () => {
  it('maps real OpenRouter fields without inventing facts', () => {
    const profile = mapOpenRouterToProfile(openRouterSample()[0] as never, '2026-09-22T00:00:00Z');
    expect(profile).toBeDefined();
    if (!profile) return;
    expect(profile.fixture).toBe(false);
    expect(profile.prices.input.perMillionUnits).toBe('0.15');
    expect(profile.prices.output.perMillionUnits).toBe('0.6');
    expect(profile.prices.cachedInput?.perMillionUnits).toBe('0.075');
    expect(profile.modalities.text).toBe('verified');
    expect(profile.modalities.image).toBe('verified');
    expect(profile.modalities.audio).toBe('unsupported');
    expect(profile.modalities.mixed).toBe('unknown');
    expect(profile.tools.genericToolCalling).toBe('verified');
    expect(profile.tools.structuredOutput).toBe('verified');
    expect(profile.providerFamily).toBe('openrouter');
    expect(profile.endpoints.providers).toEqual(['openrouter']);
    expect(profile.model.resolvedRevision).toBe('openai/gpt-4o-mini-2024-07-18');
    expect(profile.capacity.safeOutputTokens).toBe(16384);
    expect(profile.capacity.safeInputTokens).toBe(128000 - 16384);
    // Every claim is declared by OpenRouter and expires so a stale catalog stops serving.
    expect(profile.evidence.every((e) => e.kind === 'declared' && e.expiresAt !== undefined)).toBe(
      true,
    );
    expect(
      (profile as unknown as { qualityLowerBound?: string }).qualityLowerBound,
    ).toBeUndefined();
  });

  it('marks tools unsupported when the model does not declare them', () => {
    const profile = mapOpenRouterToProfile(openRouterSample()[2] as never, '2026-09-22T00:00:00Z');
    expect(profile?.tools.genericToolCalling).toBe('unsupported');
    expect(profile?.tools.structuredOutput).toBe('unsupported');
  });

  it('caps safe input below long-prompt price tiers', () => {
    const model = {
      ...(openRouterSample()[0] as object),
      pricing: {
        prompt: '0.000002',
        completion: '0.00001',
        overrides: [{ min_prompt_tokens: 100000, prompt: '0.000004' }],
      },
    };
    expect(
      mapOpenRouterToProfile(model as never, '2026-09-22T00:00:00Z')?.capacity.safeInputTokens,
    ).toBe(99999);
  });

  it('rejects models whose limits or prices are not stated instead of guessing', () => {
    const noLimit = {
      ...(openRouterSample()[0] as object),
      top_provider: { context_length: 128000 },
    };
    const noPrice = { ...(openRouterSample()[0] as object), pricing: { prompt: '0.000001' } };
    expect(explainOpenRouterMapping(noLimit as never, '2026-09-22T00:00:00Z')).toEqual({
      ok: false,
      reason: 'max completion tokens not stated',
    });
    expect(explainOpenRouterMapping(noPrice as never, '2026-09-22T00:00:00Z').ok).toBe(false);
  });

  it('imports exactly the include list and reports missing models', async () => {
    const result = await ingestCatalog({
      fetchImpl: fakeFetch(openRouterSample()),
      observedAt: '2026-09-22T00:00:00Z',
      dryRun: true,
      catalogStore: fakeStore,
      include: ['google/gemini-flash', 'openai/gpt-4o-mini', 'nobody/missing-model'],
    });
    expect(result.profiles.map((p) => p.model.model)).toEqual([
      'google/gemini-flash',
      'openai/gpt-4o-mini',
    ]);
    expect(result.missing).toEqual(['nobody/missing-model']);
    expect(result.rejected).toEqual([]);
    // No fabricated local candidate is ever added.
    expect(result.profiles.some((p) => p.endpoints.allowsLocal)).toBe(false);
  });

  it('fetches via fake transport and produces reviewable diff and immutable revision', async () => {
    const models = openRouterSample();
    const fetched = await fetchOpenRouterModels(fakeFetch(models));
    expect(fetched).toHaveLength(3);
    const run = (sourceVersion: string) =>
      ingestCatalog({
        fetchImpl: fakeFetch(models),
        observedAt: '2026-09-22T00:00:00Z',
        dryRun: true,
        catalogStore: fakeStore,
        sourceVersion,
      });
    const first = await run('openrouter@v1');
    const second = await run('openrouter@v1');
    expect(first.revision).toBe(second.revision);
    expect(first.diff).toBe(second.diff);
    expect(first.diff).toContain('openrouter@v1');
    expect((await run('openrouter@v2')).revision).not.toBe(first.revision);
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
        include: ['openai/gpt-4o-mini', 'anthropic/claude-3-haiku'],
      });
      expect(result.dryRun).toBe(true);
      expect(result.profiles.length).toBeGreaterThan(0);
      const after = await catalog.getActiveSnapshot();
      expect(after?.revision).toBe('rev_snapshot000001');
      expect(after?.records.length).toBe(3); // still synthetic
    });
  });
});
