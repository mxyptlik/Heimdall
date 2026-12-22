// Decision-feature cache (T024). Separate from catalog, tool, and final
// caches. Keys bind the tenant scope, the exact canonical input digest, the
// state-projector and rubric versions, and the relevant policy declarations:
// any relevant change misses. Coarse context buckets ride along for
// observability but never substitute for the exact digest — bucket equality
// alone never hits. Only validated successful feature results populate;
// failures, no-route outcomes, and provider errors are never cached.
import { digestCanonical } from '@heimdall/contracts';
import { BoundedCache, SingleFlight } from '../../../platform/cache.js';

export interface FeatureCacheKey {
  readonly tenantScope: string;
  readonly inputDigest: string;
  readonly contextBucket: string;
  readonly projectorVersion: string;
  readonly rubricVersions: string;
  /** Decision-threshold artifact version: recalibration changes mapped booleans. */
  readonly thresholdsVersion: string;
  readonly policyDigest: string;
  readonly toolSelectionEnabled: boolean;
  readonly toolCatalogDigest: string;
  readonly judgeVersion: string;
}

export function featureCacheKey(key: FeatureCacheKey): string {
  const digest = digestCanonical({
    scope: 'features-v1',
    tenant: key.tenantScope,
    input: key.inputDigest,
    bucket: key.contextBucket,
    projector: key.projectorVersion,
    rubrics: key.rubricVersions,
    thresholds: key.thresholdsVersion,
    policy: key.policyDigest,
    toolsEnabled: key.toolSelectionEnabled,
    toolCatalog: key.toolCatalogDigest,
    judge: key.judgeVersion,
  });
  return `features-v1:${key.tenantScope}:${digest}`;
}

export interface FeatureCacheOptions {
  readonly maxEntries: number;
  readonly maxBytes: number;
  readonly ttlMs: number;
  readonly now?: () => number;
}

export function createFeatureCache<T>(options: FeatureCacheOptions) {
  const cache = new BoundedCache<T>({
    maxEntries: options.maxEntries,
    maxBytes: options.maxBytes,
    ...(options.now === undefined ? {} : { now: options.now }),
  });
  const flights = new SingleFlight<T>();

  async function getOrCompute(
    key: FeatureCacheKey,
    loader: () => Promise<{ ok: true; value: T } | { ok: false }>,
    signal?: AbortSignal,
  ): Promise<T | null> {
    const cacheKey = featureCacheKey(key);
    const cached = cache.get(cacheKey);
    if (cached !== undefined) return cached;
    try {
      const value = await flights.load(cacheKey, loader, signal);
      cache.set(cacheKey, value, options.ttlMs);
      return value;
    } catch (error) {
      // A waiter that went away propagates cancellation; loader-reported
      // failures degrade to null instead.
      if (signal?.aborted === true) throw error;
      return null;
    }
  }

  function invalidateTenant(tenantScope: string): number {
    return cache.invalidatePrefix(`features-v1:${tenantScope}:`);
  }

  function stats() {
    return cache.snapshot();
  }

  return { getOrCompute, invalidateTenant, stats };
}

export type FeatureCache<T> = ReturnType<typeof createFeatureCache<T>>;
