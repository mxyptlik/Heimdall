// Bounded process caches and single-flight coalescing (T024). Every cache
// is separate (catalog, features, and later tool/final layers each own one),
// bounded by entries and bytes, keyed with versions, and expired per field.
// Only successful values are storable: loaders report ok/failure and
// failures never populate. Concurrent identical requests share one execution;
// a cancelled waiter detaches without aborting shared work still needed by
// others. Tenant isolation is structural: keys carry the tenant scope and
// invalidation drops a scope without touching others.
export interface CacheStats {
  hits: number;
  misses: number;
  evictions: number;
  entries: number;
  bytes: number;
}

export interface CacheOptions {
  readonly maxEntries: number;
  readonly maxBytes: number;
  readonly now?: () => number;
}

/** Result of attempting to store: stored or rejected with a reason. */
export type StoreOutcome = { stored: true } | { stored: false; reason: string };

interface Entry<V> {
  value: V;
  bytes: number;
  expiresAt: number;
}

function sizeOf(value: unknown): number {
  const text = JSON.stringify(value);
  return text === undefined ? 0 : Buffer.byteLength(text, 'utf8');
}

/** Default cap on concurrent in-flight loads per cache. Operator-tunable. */
export const DEFAULT_MAX_INFLIGHT = 256;

/** Bounded LRU cache with per-entry TTL and usage stats. */
export class BoundedCache<V> {
  private readonly entries = new Map<string, Entry<V>>();
  private readonly maxEntries: number;
  private readonly maxBytes: number;
  private readonly now: () => number;
  private stats: CacheStats = { hits: 0, misses: 0, evictions: 0, entries: 0, bytes: 0 };

  constructor(options: CacheOptions) {
    if (!Number.isInteger(options.maxEntries) || options.maxEntries < 1) {
      throw new Error('cache maxEntries must be a positive integer');
    }
    if (!Number.isInteger(options.maxBytes) || options.maxBytes < 1) {
      throw new Error('cache maxBytes must be a positive integer');
    }
    this.maxEntries = options.maxEntries;
    this.maxBytes = options.maxBytes;
    this.now = options.now ?? Date.now;
  }

  get(key: string): V | undefined {
    const entry = this.entries.get(key);
    if (!entry) {
      this.stats.misses += 1;
      return undefined;
    }
    if (entry.expiresAt <= this.now()) {
      this.entries.delete(key);
      this.stats.bytes -= entry.bytes;
      this.stats.misses += 1;
      this.refreshStats();
      return undefined;
    }
    this.entries.delete(key);
    this.entries.set(key, entry);
    this.stats.hits += 1;
    return entry.value;
  }

  /**
   * Store a value. Entries larger than the whole budget are rejected instead
   * of evicting everything beneath them; keys also count toward the budget.
   */
  set(key: string, value: V, ttlMs: number): StoreOutcome {
    const bytes = sizeOf(key) + sizeOf(value);
    if (bytes > this.maxBytes) {
      return { stored: false, reason: 'entry_exceeds_budget' };
    }
    const existing = this.entries.get(key);
    if (existing) {
      this.stats.bytes -= existing.bytes;
      this.entries.delete(key);
    }
    while (this.entries.size >= this.maxEntries) {
      const oldest = this.entries.keys().next();
      if (oldest.done) break;
      this.evict(oldest.value);
    }
    while (this.stats.bytes + bytes > this.maxBytes && this.entries.size > 0) {
      const oldest = this.entries.keys().next();
      if (oldest.done) break;
      this.evict(oldest.value);
    }
    this.entries.set(key, { value, bytes, expiresAt: this.now() + ttlMs });
    this.stats.bytes += bytes;
    this.refreshStats();
    return { stored: true };
  }

  invalidatePrefix(prefix: string): number {
    let removed = 0;
    for (const key of [...this.entries.keys()]) {
      if (key.startsWith(prefix)) {
        const entry = this.entries.get(key);
        if (entry) this.stats.bytes -= entry.bytes;
        this.entries.delete(key);
        removed += 1;
      }
    }
    this.refreshStats();
    return removed;
  }

  clear(): void {
    this.entries.clear();
    this.stats.bytes = 0;
    this.refreshStats();
  }

  snapshot(): CacheStats {
    return { ...this.stats };
  }

  private evict(key: string): void {
    const entry = this.entries.get(key);
    if (entry) this.stats.bytes -= entry.bytes;
    this.entries.delete(key);
    this.stats.evictions += 1;
  }

  private refreshStats(): void {
    this.stats.entries = this.entries.size;
  }
}

export type LoadResult<V> = { readonly ok: true; readonly value: V } | { readonly ok: false };

interface Flight<V> {
  shared: Promise<V>;
}

/**
 * Coalesce concurrent loads by key. The loader runs once per key; every
 * waiter shares the outcome. A waiter that aborts detaches with an abort
 * error while shared work runs to completion for the rest. Failures never
 * populate any cache: callers store only ok:true outcomes.
 */
export class SingleFlight<V> {
  private readonly flights = new Map<string, Flight<V>>();
  private readonly maxInflight: number;

  constructor(maxInflight: number = DEFAULT_MAX_INFLIGHT) {
    if (!Number.isInteger(maxInflight) || maxInflight < 1) {
      throw new Error('single-flight bound must be a positive integer');
    }
    this.maxInflight = maxInflight;
  }

  async load(key: string, loader: () => Promise<LoadResult<V>>, signal?: AbortSignal): Promise<V> {
    let flight = this.flights.get(key);
    if (!flight) {
      if (this.flights.size >= this.maxInflight) {
        throw new Error(`single-flight bound of ${this.maxInflight} exceeded`);
      }
      let resolve!: (value: V) => void;
      let reject!: (reason: unknown) => void;
      const shared = new Promise<V>((resolveFn, rejectFn) => {
        resolve = resolveFn;
        reject = rejectFn;
      });
      flight = { shared };
      this.flights.set(key, flight);
      loader().then(
        (outcome) => {
          this.flights.delete(key);
          if (outcome.ok) resolve(outcome.value);
          else reject(new Error(`load failed for ${key}`));
        },
        (error: unknown) => {
          this.flights.delete(key);
          reject(error);
        },
      );
    }
    const active = flight;
    if (signal?.aborted === true) throw new Error(`waiter aborted for ${key}`);
    if (!signal) return active.shared;
    return new Promise<V>((resolveWaiter, rejectWaiter) => {
      const onAbort = (): void => {
        signal.removeEventListener('abort', onAbort);
        rejectWaiter(new Error(`waiter aborted for ${key}`));
      };
      signal.addEventListener('abort', onAbort, { once: true });
      active.shared.then(
        (value) => {
          signal.removeEventListener('abort', onAbort);
          resolveWaiter(value);
        },
        (error: unknown) => {
          signal.removeEventListener('abort', onAbort);
          rejectWaiter(error);
        },
      );
    });
  }

  pendingKeys(): string[] {
    return [...this.flights.keys()];
  }
}
