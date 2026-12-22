// Catalog read-through cache (T024). Separate from feature, tool, and
// final caches with its own bounds and TTL. Keys carry the tenant scope and
// the snapshot revision: version, policy, or permission changes miss
// naturally, and tenant scopes never share entries. Only successful snapshot
// reads populate; failures and empty results stay uncached.
import { BoundedCache, SingleFlight } from '../../../platform/cache.js';
import type { CatalogStore, SnapshotPayload } from './publish.js';

export interface CatalogCacheOptions {
  readonly maxEntries: number;
  readonly maxBytes: number;
  readonly ttlMs: number;
  readonly now?: () => number;
}

export function catalogCacheKey(tenantScope: string, snapshotRevision: string): string {
  return `catalog:v1:${tenantScope}:${snapshotRevision}`;
}

export function createCatalogCache(store: CatalogStore, options: CatalogCacheOptions) {
  const cache = new BoundedCache<SnapshotPayload>({
    maxEntries: options.maxEntries,
    maxBytes: options.maxBytes,
    ...(options.now === undefined ? {} : { now: options.now }),
  });
  const flights = new SingleFlight<SnapshotPayload>();

  async function getSnapshot(
    tenantScope: string,
    snapshotRevision: string,
    signal?: AbortSignal,
  ): Promise<SnapshotPayload | null> {
    const key = catalogCacheKey(tenantScope, snapshotRevision);
    const cached = cache.get(key);
    if (cached) return cached;
    try {
      const loaded = await flights.load(
        key,
        async () => {
          const snapshot = await store.getActiveSnapshot();
          if (!snapshot || snapshot.revision !== snapshotRevision) return { ok: false as const };
          return { ok: true as const, value: snapshot };
        },
        signal,
      );
      cache.set(key, loaded, options.ttlMs);
      return loaded;
    } catch (error) {
      if (signal?.aborted === true) throw error;
      return null;
    }
  }

  function invalidateTenant(tenantScope: string): number {
    return cache.invalidatePrefix(`catalog:v1:${tenantScope}:`);
  }

  function stats() {
    return cache.snapshot();
  }

  return { getSnapshot, invalidateTenant, stats };
}

export type CatalogCache = ReturnType<typeof createCatalogCache>;
