// T024 acceptance: bounded memory, versioned keys, expiry, single-flight
// sharing, abort detachment, tenant isolation, and no negative caching.
import { describe, expect, it } from 'vitest';
import { BoundedCache, SingleFlight } from '../src/platform/cache.js';

describe('bounded cache', () => {
  it('evicts least-recently-used entries beyond bounds', () => {
    let now = 0;
    const cache = new BoundedCache<string>({ maxEntries: 2, maxBytes: 1 << 20, now: () => now });
    cache.set('a', 'x', 1000);
    cache.set('b', 'y', 1000);
    expect(cache.get('a')).toBe('x');
    cache.set('c', 'z', 1000);
    expect(cache.get('b')).toBeUndefined();
    expect(cache.get('a')).toBe('x');
    expect(cache.snapshot().evictions).toBe(1);
    expect(cache.snapshot().entries).toBeLessThanOrEqual(2);
  });

  it('expires entries by field TTL', () => {
    let now = 0;
    const cache = new BoundedCache<string>({ maxEntries: 10, maxBytes: 1 << 20, now: () => now });
    cache.set('a', 'x', 100);
    expect(cache.get('a')).toBe('x');
    now = 101;
    expect(cache.get('a')).toBeUndefined();
  });

  it('rejects oversized entries and invalid budgets', () => {
    let now = 0;
    const cache = new BoundedCache<string>({ maxEntries: 10, maxBytes: 10, now: () => now });
    expect(cache.set('k', 'x'.repeat(100), 1000)).toEqual({
      stored: false,
      reason: 'entry_exceeds_budget',
    });
    expect(cache.get('k')).toBeUndefined();
    expect(cache.snapshot().entries).toBe(0);
    expect(() => new BoundedCache<string>({ maxEntries: 0, maxBytes: 10 })).toThrow();
    expect(() => new BoundedCache<string>({ maxEntries: 10, maxBytes: 0 })).toThrow();
  });

  it('counts encoded bytes including keys and unicode', () => {
    let now = 0;
    const cache = new BoundedCache<string>({ maxEntries: 10, maxBytes: 1000, now: () => now });
    expect(cache.set('kéy', '✓✓✓', 1000)).toEqual({ stored: true });
    const bytes = Buffer.byteLength('"kéy"', 'utf8') + Buffer.byteLength('"✓✓✓"', 'utf8');
    expect(cache.snapshot().bytes).toBe(bytes);
  });

  it('bounds memory by bytes with stats to prove it', () => {
    let now = 0;
    const cache = new BoundedCache<string>({ maxEntries: 1000, maxBytes: 100, now: () => now });
    for (let i = 0; i < 20; i += 1) cache.set(`k${i}`, 'x'.repeat(20), 1000);
    const stats = cache.snapshot();
    expect(stats.bytes).toBeLessThanOrEqual(100);
    expect(stats.evictions).toBeGreaterThan(0);
  });

  it('invalidates tenant scopes without touching others', () => {
    let now = 0;
    const cache = new BoundedCache<string>({ maxEntries: 10, maxBytes: 1 << 20, now: () => now });
    cache.set('catalog:v1:ten_a:rev1', 'x', 1000);
    cache.set('catalog:v1:ten_b:rev1', 'y', 1000);
    expect(cache.invalidatePrefix('catalog:v1:ten_a:')).toBe(1);
    expect(cache.get('catalog:v1:ten_a:rev1')).toBeUndefined();
    expect(cache.get('catalog:v1:ten_b:rev1')).toBe('y');
  });
});

describe('single flight', () => {
  it('shares one execution across concurrent waiters', async () => {
    const flights = new SingleFlight<string>();
    let calls = 0;
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const loader = async (): Promise<{ ok: true; value: string } | { ok: false }> => {
      calls += 1;
      await gate;
      return { ok: true, value: 'shared' };
    };
    const first = flights.load('k', loader);
    const second = flights.load('k', loader);
    expect(flights.pendingKeys()).toEqual(['k']);
    release();
    expect(await first).toBe('shared');
    expect(await second).toBe('shared');
    expect(calls).toBe(1);
    expect(flights.pendingKeys()).toEqual([]);
  });

  it('detaches aborted waiters without stopping shared work', async () => {
    const flights = new SingleFlight<string>();
    let release!: (value: { ok: true; value: string }) => void;
    const gate = new Promise<{ ok: true; value: string }>((resolve) => {
      release = resolve;
    });
    const loader = async (): Promise<{ ok: true; value: string } | { ok: false }> => gate;
    const controller = new AbortController();
    const aborted = flights.load('k', loader, controller.signal);
    const kept = flights.load('k', loader);
    controller.abort();
    await expect(aborted).rejects.toThrow('waiter aborted');
    release({ ok: true, value: 'done' });
    expect(await kept).toBe('done');
  });

  it('propagates loader failure to every waiter without caching it', async () => {
    const flights = new SingleFlight<string>();
    let calls = 0;
    const loader = async (): Promise<{ ok: true; value: string } | { ok: false }> => {
      calls += 1;
      return { ok: false };
    };
    await expect(flights.load('k', loader)).rejects.toThrow();
    await expect(flights.load('k', loader)).rejects.toThrow();
    expect(calls).toBe(2);
  });

  it('bounds concurrent in-flight loads', async () => {
    const flights = new SingleFlight<string>(1);
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const loader = async (): Promise<{ ok: true; value: string } | { ok: false }> => {
      await gate;
      return { ok: true, value: 'v' };
    };
    const first = flights.load('a', loader);
    await expect(flights.load('b', loader)).rejects.toThrow('single-flight bound');
    release();
    expect(await first).toBe('v');
    expect(() => new SingleFlight<string>(0)).toThrow();
  });
});
