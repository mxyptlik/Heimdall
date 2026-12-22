// T024 acceptance: catalog read-through per tenant/revision; feature keys
// bind exact digests plus versions; buckets never substitute; failures never
// populate; tenant invalidation is scoped.
import { describe, expect, it } from 'vitest';
import { catalogCacheKey, createCatalogCache } from '../src/modules/catalog/public.js';
import {
  createFeatureCache,
  featureCacheKey,
  type FeatureCacheKey,
} from '../src/modules/understanding/public.js';
import type { CatalogStore, SnapshotPayload } from '../src/modules/catalog/public.js';

function snapshot(revision: string): SnapshotPayload {
  return {
    revision: revision as SnapshotPayload['revision'],
    records: [],
    createdAt: '2026-09-22T00:00:00Z',
  };
}

describe('catalog read-through cache', () => {
  it('hits on revision, misses on change, and isolates tenants', async () => {
    let loads = 0;
    let active: SnapshotPayload | null = snapshot('rev_snapshot0001');
    const store = {
      getActiveSnapshot: async () => {
        loads += 1;
        return active;
      },
    } as unknown as CatalogStore;
    const cache = createCatalogCache(store, { maxEntries: 10, maxBytes: 1 << 20, ttlMs: 60000 });
    expect(await cache.getSnapshot('ten_a', 'rev_snapshot0001')).toEqual(active);
    expect(await cache.getSnapshot('ten_a', 'rev_snapshot0001')).toEqual(active);
    expect(loads).toBe(1);
    expect(await cache.getSnapshot('ten_b', 'rev_snapshot0001')).toEqual(active);
    expect(loads).toBe(2);
    active = snapshot('rev_snapshot0002');
    expect(await cache.getSnapshot('ten_a', 'rev_snapshot0002')).toEqual(active);
    expect(loads).toBe(3);
    expect(catalogCacheKey('ten_a', 'rev_snapshot0001')).not.toBe(
      catalogCacheKey('ten_a', 'rev_snapshot0002'),
    );
  });

  it('never caches missing snapshots', async () => {
    let loads = 0;
    const store = {
      getActiveSnapshot: async () => {
        loads += 1;
        return null;
      },
    } as unknown as CatalogStore;
    const cache = createCatalogCache(store, { maxEntries: 10, maxBytes: 1 << 20, ttlMs: 60000 });
    expect(await cache.getSnapshot('ten_a', 'rev_missing')).toBeNull();
    expect(await cache.getSnapshot('ten_a', 'rev_missing')).toBeNull();
    expect(loads).toBe(2);
  });
});

function featureKey(partial: Partial<FeatureCacheKey> = {}): FeatureCacheKey {
  return {
    tenantScope: 'ten_a',
    inputDigest: 'digest-1',
    contextBucket: 'bucket-s',
    projectorVersion: 'v1',
    rubricVersions: 'continuity:v1',
    thresholdsVersion: 'provisional-v1',
    policyDigest: 'policy-1',
    toolSelectionEnabled: false,
    toolCatalogDigest: 'tools-empty',
    judgeVersion: 'test-judge:v1',
    ...partial,
  };
}

describe('feature cache', () => {
  it('reuses exact hits and misses on any relevant change', async () => {
    let loads = 0;
    const cache = createFeatureCache<{ keep: boolean }>({
      maxEntries: 10,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const loader = async (): Promise<{ ok: true; value: { keep: boolean } } | { ok: false }> => {
      loads += 1;
      return { ok: true, value: { keep: true } };
    };
    expect(await cache.getOrCompute(featureKey(), loader)).toEqual({ keep: true });
    expect(await cache.getOrCompute(featureKey(), loader)).toEqual({ keep: true });
    expect(loads).toBe(1);
    expect(await cache.getOrCompute(featureKey({ policyDigest: 'policy-2' }), loader)).toEqual({
      keep: true,
    });
    expect(loads).toBe(2);
    expect(
      await cache.getOrCompute(featureKey({ rubricVersions: 'continuity:v2' }), loader),
    ).toEqual({ keep: true });
    expect(loads).toBe(3);
  });

  it('never substitutes bucket equality for the exact digest', async () => {
    let loads = 0;
    const cache = createFeatureCache<string>({ maxEntries: 10, maxBytes: 1 << 20, ttlMs: 60000 });
    const loader = async (value: string): Promise<{ ok: true; value: string } | { ok: false }> => {
      loads += 1;
      return { ok: true, value };
    };
    const bucket = 'bucket-s';
    expect(
      await cache.getOrCompute(featureKey({ inputDigest: 'd1', contextBucket: bucket }), () =>
        loader('one'),
      ),
    ).toBe('one');
    expect(
      await cache.getOrCompute(featureKey({ inputDigest: 'd2', contextBucket: bucket }), () =>
        loader('two'),
      ),
    ).toBe('two');
    expect(loads).toBe(2);
    expect(featureCacheKey(featureKey({ inputDigest: 'd1' }))).not.toBe(
      featureCacheKey(featureKey({ inputDigest: 'd2' })),
    );
  });

  it('isolates tenants and invalidates by scope', async () => {
    const cache = createFeatureCache<string>({ maxEntries: 10, maxBytes: 1 << 20, ttlMs: 60000 });
    let loads = 0;
    const loader = async (): Promise<{ ok: true; value: string } | { ok: false }> => {
      loads += 1;
      return { ok: true, value: 'v' };
    };
    await cache.getOrCompute(featureKey({ tenantScope: 'ten_a' }), loader);
    await cache.getOrCompute(featureKey({ tenantScope: 'ten_b' }), loader);
    expect(loads).toBe(2);
    expect(cache.invalidateTenant('ten_a')).toBe(1);
    expect(cache.stats().entries).toBe(1);
  });

  it('never caches failures', async () => {
    const cache = createFeatureCache<string>({ maxEntries: 10, maxBytes: 1 << 20, ttlMs: 60000 });
    let loads = 0;
    const failing = async (): Promise<{ ok: true; value: string } | { ok: false }> => {
      loads += 1;
      return { ok: false };
    };
    expect(await cache.getOrCompute(featureKey(), failing)).toBeNull();
    expect(await cache.getOrCompute(featureKey(), failing)).toBeNull();
    expect(loads).toBe(2);
  });
});
