// T034 HTTP invocation tests. Black-box via inject, fake provider.
// Verify abort, fragmentation, idempotency, no fallback after commit, error headers.

import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import { createGatewayServer } from '../src/http/server.js';
import { createFeatureCache } from '../src/modules/understanding/public.js';
import type { FeatureBundle } from '../src/modules/understanding/public.js';
import type { JudgeFn } from '../src/modules/understanding/public.js';
import type { CandidateProfile, PolicyRule, TenantId, RouteRequest } from '@heimdall/contracts';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createCatalogStore, publishStagedCatalog } from '../src/modules/catalog/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import pg from 'pg';
import type { CompletionProvider } from '../src/modules/invocation/public.js';
import type { StreamEvent } from '@heimdall/contracts';
import { validatorFor } from '@heimdall/contracts';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

function loadFixture(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}
function platformRule(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'test-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}
function chatRequest(): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_tenant000001',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'hello from http' }] }],
  };
}
function scriptedJudge(): JudgeFn {
  return (async (_state, questions) => {
    const mapped: Record<
      string,
      | { question: string; probability: number }
      | { question: string; distribution: { option: string; probability: number }[] }
    > = {};
    for (const q of questions) {
      if (q.name === 'continuity') mapped[q.name] = { question: q.name, probability: 0.8 };
      else if (q.name === 'intent')
        mapped[q.name] = {
          question: q.name,
          distribution: [{ option: 'bug-fix', probability: 1 }],
        };
      else mapped[q.name] = { question: q.name, probability: 0.5 };
    }
    return {
      ok: true,
      result: { answers: mapped, model: 'test-judge', usage: { inputTokens: 10, outputTokens: 2 } },
    };
  }) as JudgeFn;
}
function candidateInputs(records: CandidateProfile[]) {
  const ids = new Set(records.map((r) => r.candidateId));
  return (record: CandidateProfile) => {
    if (!ids.has(record.candidateId)) return undefined;
    return {
      costs: {
        expectedCost: { currency: 'USD', amount: '0.10' },
        qualityLowerBound: '0.9',
        successRate: '0.999',
      },
      measurements: { qualityLowerBound: '0.9', successRate: '0.999', p99Ms: 100 },
    };
  };
}
function textStream(text: string): StreamEvent[] {
  return [
    { attempt: 'att_test000001' as never, seq: 0, kind: 'text', delta: text } as StreamEvent,
    {
      attempt: 'att_test000001' as never,
      seq: 1,
      kind: 'finish',
      reason: 'completed',
    } as StreamEvent,
  ];
}
function hangingProvider(calls: string[]): CompletionProvider {
  return {
    id: 'hanging',
    invoke: async (req, opts) => {
      calls.push(req.candidateId);
      return {
        actual: { provider: 'test', model: req.model },
        events: {
          async *[Symbol.asyncIterator]() {
            yield {
              attempt: 'att_test000001' as never,
              seq: 0,
              kind: 'text',
              delta: 'partial',
            } as StreamEvent;
            await new Promise<void>((_, reject) =>
              opts.signal.addEventListener('abort', () => reject(new Error('aborted')), {
                once: true,
              }),
            );
            // Never finish
          },
        },
      };
    },
  };
}

describePg('invocation http', () => {
  let pool: pg.Pool;
  let apiKey: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_invocation_http');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_invocation_http'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const access = createAccessStore(pool);
    await access.publishPolicy(
      'ten_platform0000' as TenantId,
      'pol_platform0001',
      platformRule(),
      true,
    );
    await access.publishPolicy('ten_invhttp00001', 'pol_tenant000001', platformRule(), true);
    const issued = await access.issueApiKey('ten_invhttp00001', 'http-invocation', false);
    if (!issued.ok) throw new Error('key');
    apiKey = issued.value.key;
    const catalog = createCatalogStore(pool);
    await publishStagedCatalog(catalog, loadFixture(), {
      snapshotId: 'rev_snapshot000001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });
  });

  async function serverWith(
    providers: Record<string, CompletionProvider>,
    store?: Map<string, unknown>,
    invocationStore?: unknown,
  ) {
    const access = createAccessStore(pool);
    const catalog = createCatalogStore(pool);
    const cache = createFeatureCache<FeatureBundle>({
      maxEntries: 100,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const routeDeps = {
      stores: {
        verifyApiKey: (key: string) => access.verifyApiKey(key),
        getPolicy: (tenant: TenantId, version: string) =>
          access.getPolicy(tenant, version as never),
        latestPolicyVersion: (tenant: TenantId) => access.latestPolicyVersion(tenant),
        getActiveSnapshot: () => catalog.getActiveSnapshot(),
      },
      cache,
      judge: scriptedJudge(),
      classifierEndpoints: {
        regions: ['synthetic-region-1'],
        providers: ['synthetic-hosted-alpha'],
      },
      judgeVersion: 'test-judge:v1',
      estimateTokens: (text: string) => Math.ceil(text.length / 4),
      estimateToolTokens: (def: unknown) => JSON.stringify(def).length,
      resolveCandidateInputs: candidateInputs(loadFixture()),
      allowFixture: true,
    };
    return createGatewayServer({
      routeDeps: routeDeps as never,
      providers,
      idempotencyStore: store,
      ...(invocationStore === undefined ? {} : { invocationStore: invocationStore as never }),
    });
  }

  it('aborts provider on client disconnect', async () => {
    const calls: string[] = [];
    let aborted = false;
    const provider: CompletionProvider = {
      id: 'hanging',
      invoke: async (_req, opts) => {
        calls.push('called');
        if (opts.signal.aborted) aborted = true;
        opts.signal.addEventListener('abort', () => {
          aborted = true;
        });
        return {
          actual: { provider: 'test', model: 'cand_synthalpha01' },
          events: {
            async *[Symbol.asyncIterator]() {
              yield {
                attempt: 'att_test000001' as never,
                seq: 0,
                kind: 'text',
                delta: 'partial',
              } as StreamEvent;
              if (opts.signal.aborted) throw new Error('aborted');
              await new Promise<void>((_, reject) => {
                if (opts.signal.aborted) reject(new Error('aborted'));
                else
                  opts.signal.addEventListener('abort', () => reject(new Error('aborted')), {
                    once: true,
                  });
              });
            },
          },
        };
      },
    };
    const app = await serverWith({ cand_synthalpha01: provider });
    await app.listen({ port: 0 });
    const address = app.server.address() as { port: number };
    const controller = new AbortController();
    const fetchPromise = fetch(`http://127.0.0.1:${address.port}/v1/invocations`, {
      method: 'POST',
      headers: {
        authorization: `Bearer ${apiKey}`,
        'content-type': 'application/json',
        accept: 'text/event-stream',
      },
      body: JSON.stringify({ routeRequest: chatRequest(), idempotencyKey: 'abort-test' }),
      signal: controller.signal,
    });
    // Wait for provider to be called, then abort
    for (let i = 0; i < 50 && calls.length === 0; i += 1) {
      await new Promise<void>((resolve) => setTimeout(resolve, 100));
    }
    expect(calls.length).toBe(1);
    controller.abort();
    try {
      await fetchPromise;
    } catch {
      // Expected abort
    }
    // Wait for abort to propagate to provider (server's close + signal)
    await new Promise<void>((resolve) => setTimeout(resolve, 1000));
    expect(calls.length).toBe(1);
    expect(aborted).toBe(true);
    await app.close();
  }, 15000);

  it('handles fragmentation and backpressure via SSE', async () => {
    const largeText = 'x'.repeat(50000);
    const provider: CompletionProvider = {
      id: 'large',
      invoke: async () => ({
        actual: { provider: 'test', model: 'cand_synthalpha01' },
        events: (async function* () {
          // Fragment into many small deltas to test fragmentation
          for (let i = 0; i < largeText.length; i += 1000) {
            yield {
              attempt: 'att_test000001' as never,
              seq: i / 1000,
              kind: 'text',
              delta: largeText.slice(i, i + 1000),
            } as StreamEvent;
          }
          yield {
            attempt: 'att_test000001' as never,
            seq: 999,
            kind: 'finish',
            reason: 'completed',
          } as StreamEvent;
        })(),
      }),
    };
    const app = await serverWith({ cand_synthalpha01: provider });
    const res = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'text/event-stream' },
      payload: { routeRequest: chatRequest(), idempotencyKey: 'frag-test' },
    });
    expect(res.statusCode).toBe(200);
    expect(res.headers['content-type']).toContain('text/event-stream');
    // Each event is one SSE frame; we check that at least one data frame exists
    expect(res.body).toContain('data:');
    await app.close();
  });

  it('returns a contract-valid invocationResult envelope in JSON mode', async () => {
    const provider: CompletionProvider = {
      id: 'envelope',
      invoke: async () => ({
        actual: { provider: 'test', model: 'cand_synthalpha01' },
        events: (async function* () {
          yield* textStream('hello');
        })(),
      }),
    };
    const app = await serverWith({ cand_synthalpha01: provider });
    const res = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: { routeRequest: chatRequest(), idempotencyKey: 'envelope-test' },
    });
    expect(res.statusCode).toBe(200);
    const body = JSON.parse(res.body) as {
      status: string;
      candidateId: string;
      events: unknown[];
    };
    expect(body.status).toBe('completed');
    expect(body.candidateId).toBe('cand_synthalpha01');
    expect(Array.isArray(body.events)).toBe(true);
    expect(validatorFor('invocationResult')(body)).toBe(true);
    await app.close();
  });

  it('does not duplicate provider call on retried idempotency key', async () => {
    let calls = 0;
    const provider: CompletionProvider = {
      id: 'counting',
      invoke: async () => {
        calls += 1;
        return {
          actual: { provider: 'test', model: 'cand_synthalpha01' },
          events: (async function* () {
            yield* textStream('hi');
          })(),
        };
      },
    };
    const store = new Map<string, unknown>();
    const app = await serverWith({ cand_synthalpha01: provider }, store);
    const payload = { routeRequest: chatRequest(), idempotencyKey: 'dup-key' };
    const first = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload,
    });
    expect(first.statusCode).toBe(200);
    expect(calls).toBe(1);
    const second = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload,
    });
    expect(second.statusCode).toBe(200);
    expect(calls).toBe(1); // No second call
    expect(second.body).toBe(first.body);
    // Different payload with same key => conflict
    const conflict = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: {
        routeRequest: {
          ...chatRequest(),
          messages: [{ role: 'user', content: [{ type: 'text', text: 'different' }] }],
        },
        idempotencyKey: 'dup-key',
      },
    });
    expect(conflict.statusCode).toBe(409);
    await app.close();
  });

  it('does not stream fallback after commitment (no splice)', async () => {
    const provider: CompletionProvider = {
      id: 'commit',
      invoke: async () => ({
        actual: { provider: 'test', model: 'cand_synthalpha01' },
        events: (async function* () {
          yield {
            attempt: 'att_test000001' as never,
            seq: 0,
            kind: 'text',
            delta: 'committed',
          } as StreamEvent;
          // Simulate provider error after commit - coordinator should not fallback to another model within same answer
          yield {
            attempt: 'att_test000001' as never,
            seq: 1,
            kind: 'error',
            error: { code: 'PROVIDER_UNAVAILABLE', message: 'fail', retryable: true },
          } as StreamEvent;
        })(),
      }),
    };
    const app = await serverWith({ cand_synthalpha01: provider, cand_synthbeta002: provider });
    const res = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'text/event-stream' },
      payload: { routeRequest: chatRequest(), idempotencyKey: 'commit-test' },
    });
    expect(res.statusCode).toBe(200);
    // After commit, the stream should contain the committed text and then an error/interrupted, but not a second model's text
    expect(res.body).toContain('committed');
    // Should not contain a second model's candidateId
    expect(res.body).not.toContain('cand_synthbeta002');
    await app.close();
  });

  it('returns correct error before/after headers', async () => {
    // Before headers: invalid routeRequest should be 400 JSON
    const app1 = await serverWith({});
    const before = await app1.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: {
        routeRequest: {
          applicationProfile: 'coding-agent',
          policyRef: 'pol_tenant000001',
          messages: [],
        },
        idempotencyKey: 'err-before',
      },
    });
    expect(before.statusCode).toBe(400);
    expect(before.headers['content-type']).toContain('application/json');
    await app1.close();

    // After headers: provider error after commit should be SSE interrupted, not JSON status
    const failingProvider: CompletionProvider = {
      id: 'failing',
      invoke: async () => ({
        actual: { provider: 'test', model: 'cand_synthalpha01' },
        events: (async function* () {
          yield {
            attempt: 'att_test000001' as never,
            seq: 0,
            kind: 'text',
            delta: 'hi',
          } as StreamEvent;
          throw new Error('provider fail after headers');
        })(),
      }),
    };
    const app2 = await serverWith({ cand_synthalpha01: failingProvider });
    const after = await app2.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'text/event-stream' },
      payload: { routeRequest: chatRequest(), idempotencyKey: 'err-after' },
    });
    expect(after.statusCode).toBe(200);
    expect(after.headers['content-type']).toContain('text/event-stream');
    // After commit, error becomes interrupted with the committed prefix
    expect(after.body).toContain('event: interrupted');
    await app2.close();
  });
  /*
   * The durable cap could only see settled spend before this, so N simultaneous requests
   * each observed the same headroom. These assert the wiring that closes it: budget is held
   * BEFORE the provider is reached, against the policy cap plus the overspend allowance, and
   * released on the way out — including when the attempt is aborted rather than completed.
   */
  it('holds budget before dispatch against the cap plus the allowance, and releases it after', async () => {
    const reserved: {
      tenantId: string;
      amount: { currency: string; amount: string };
      cap: { currency: string; amount: string };
    }[] = [];
    const released: { tenantId: string; id: number }[] = [];
    const invocationStore = {
      claimAttempt: async () => ({
        ok: true as const,
        value: { status: 'claimed' as const, claimId: 1 },
      }),
      committedSpendMinor: async () => ({
        confirmedMinor: '0',
        uncertainMinor: '0',
        currency: 'USD',
      }),
      heldBudgetMinor: async () => '0',
      reserveBudget: async (input: never) => {
        reserved.push(input as never);
        return { ok: true as const, id: 42 };
      },
      releaseBudgetReservation: async (input: never) => {
        released.push(input as never);
      },
    };

    let called = false;
    const provider: CompletionProvider = {
      id: 'hang',
      invoke: async (_req, opts) => {
        called = true;
        await new Promise<void>((resolve) => {
          if (opts.signal.aborted) return resolve();
          opts.signal.addEventListener('abort', () => resolve());
        });
        throw new Error('aborted');
      },
    };

    const app = await serverWith({ cand_synthalpha01: provider }, undefined, invocationStore);
    await app.listen({ port: 0 });
    const address = app.server.address() as { port: number };

    const controller = new AbortController();
    let status = -1;
    let responseHeaders = '';
    let responseBody = '';
    const inflight = fetch(`http://127.0.0.1:${address.port}/v1/invocations`, {
      method: 'POST',
      headers: { authorization: `Bearer ${apiKey}`, 'content-type': 'application/json' },
      body: JSON.stringify({ routeRequest: chatRequest(), idempotencyKey: 'reserve-test' }),
      signal: controller.signal,
    })
      .then(async (r) => {
        status = r.status;
        responseHeaders = [...r.headers.entries()].map(([k, v]) => `${k}=${v}`).join(' ');
        // Only on the error path: a successful response is an open SSE stream.
        if (!r.ok) responseBody = (await r.text()).slice(0, 300);
        return r;
      })
      .catch(() => undefined);

    for (let i = 0; i < 50 && !called; i += 1) {
      await new Promise<void>((resolve) => setTimeout(resolve, 100));
    }

    // Held before the provider was reached, which is the whole point.
    expect(reserved.length, `status=${status} body=${responseBody}`).toBe(1);
    expect(reserved[0]?.tenantId).toBeTruthy();
    expect(reserved[0]?.amount.currency).toBe('USD');
    expect(Number(reserved[0]?.amount.amount)).toBeGreaterThan(0);
    // The enforced ceiling is the policy cap plus the allowance, exactly: 100.00 * 1.2.
    expect(reserved[0]?.cap.amount).toBe('120.000');

    controller.abort();
    await inflight;
    await new Promise<void>((resolve) => setTimeout(resolve, 500));

    // Released on the abort path too, and exactly once.
    expect(released).toHaveLength(1);
    expect(released[0]?.id).toBe(42);
    expect(called).toBe(true);
    await app.close();
  }, 15000);
});
