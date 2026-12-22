// T036 compat HTTP tests. Black-box via inject (plus one real-fetch abort
// test): official-client shapes in, official shapes out, native pipeline
// underneath. Auth and hard eligibility are never bypassed.

import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import { createGatewayServer } from '../src/http/server.js';
import { createFeatureCache } from '../src/modules/understanding/public.js';
import type { FeatureBundle } from '../src/modules/understanding/public.js';
import type { JudgeFn } from '../src/modules/understanding/public.js';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { CandidateProfile, PolicyRule, RouteRequest, TenantId } from '@heimdall/contracts';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createCatalogStore, publishStagedCatalog } from '../src/modules/catalog/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import pg from 'pg';
import type { CompletionProvider } from '../src/modules/invocation/public.js';
import type { StreamEvent } from '@heimdall/contracts';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const MODEL = 'cand_synthalpha01';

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
function textProvider(text: string, calls: string[]): CompletionProvider {
  return {
    id: 'text',
    invoke: async (req) => {
      calls.push(req.candidateId);
      return {
        actual: { provider: 'test', model: req.model },
        events: (async function* () {
          yield { attempt: 'att_test000001', seq: 0, kind: 'text', delta: text } as StreamEvent;
          yield {
            attempt: 'att_test000001',
            seq: 1,
            kind: 'usage',
            usage: { inputTokens: 10, outputTokens: 5 },
          } as StreamEvent;
          yield {
            attempt: 'att_test000001',
            seq: 2,
            kind: 'finish',
            reason: 'completed',
          } as StreamEvent;
        })(),
      };
    },
  };
}

describePg('compat http', () => {
  let pool: pg.Pool;
  let apiKey: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_compat');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_compat'), 8);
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
    await access.publishPolicy('ten_compat0000001', 'pol_tenant000001', platformRule(), true);
    const issued = await access.issueApiKey('ten_compat0000001', 'compat-test', false);
    if (!issued.ok) throw new Error('key issuance failed');
    apiKey = issued.value.key;
    const catalog = createCatalogStore(pool);
    const published = await publishStagedCatalog(catalog, loadFixture(), {
      snapshotId: 'rev_snapshot000001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });
    if (!published.ok) throw new Error('fixture publish failed');
  });

  async function serverWith(providers: Record<string, CompletionProvider>) {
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
      compat: { policyRef: 'pol_tenant000001', applicationProfile: 'chat' },
    });
  }

  it('answers chat completions with an official-shaped response', async () => {
    const calls: string[] = [];
    const app = await serverWith({
      [MODEL]: textProvider('Recursion is a function calling itself.', calls),
    });
    const res = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: {
        model: MODEL,
        messages: [{ role: 'user', content: 'Explain recursion in one sentence.' }],
      },
    });
    expect(res.statusCode).toBe(200);
    const body = JSON.parse(res.body) as Record<string, unknown>;
    expect(body['object']).toBe('chat.completion');
    expect(String(body['id'])).toMatch(/^chatcmpl_/);
    expect(body['model']).toBe(MODEL);
    const choice = (body['choices'] as unknown[])[0] as Record<string, unknown>;
    expect(choice['finish_reason']).toBe('stop');
    expect((choice['message'] as Record<string, unknown>)['content']).toBe(
      'Recursion is a function calling itself.',
    );
    expect(body['usage']).toEqual({ prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 });
    expect(body['heimdall_candidate']).toBe(MODEL);
    expect(calls).toEqual([MODEL]);
    await app.close();
  });

  it('streams chat tool calls with stable indexes and [DONE]', async () => {
    const provider: CompletionProvider = {
      id: 'tools',
      invoke: async () => ({
        actual: { provider: 'test', model: MODEL },
        events: (async function* () {
          yield {
            attempt: 'att_test000001',
            seq: 0,
            kind: 'tool_call',
            callId: 'call_1',
            name: 'search',
            argumentsFragment: '{"q":',
          } as StreamEvent;
          yield {
            attempt: 'att_test000001',
            seq: 1,
            kind: 'tool_call',
            callId: 'call_1',
            argumentsFragment: '"x"}',
          } as StreamEvent;
          yield {
            attempt: 'att_test000001',
            seq: 2,
            kind: 'finish',
            reason: 'completed',
          } as StreamEvent;
        })(),
      }),
    };
    const app = await serverWith({ [MODEL]: provider });
    const res = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'text/event-stream' },
      payload: {
        model: MODEL,
        stream: true,
        messages: [{ role: 'user', content: 'Search for x' }],
        tools: [{ type: 'function', function: { name: 'search', parameters: { type: 'object' } } }],
      },
    });
    expect(res.statusCode).toBe(200);
    expect(res.headers['content-type']).toContain('text/event-stream');
    expect(res.body).toContain('tool_calls');
    expect(res.body).toContain('data: [DONE]');
    // Both fragments share index 0.
    expect(res.body.match(/"index":0/g)?.length).toBeGreaterThanOrEqual(2);
    await app.close();
  });

  it('answers responses with output items and streams deltas', async () => {
    const calls: string[] = [];
    const app = await serverWith({ [MODEL]: textProvider('Hi there.', calls) });
    const res = await app.inject({
      method: 'POST',
      url: '/v1/responses',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { model: MODEL, instructions: 'Be concise.', input: 'Say hi.' },
    });
    expect(res.statusCode).toBe(200);
    const body = JSON.parse(res.body) as Record<string, unknown>;
    expect(body['object']).toBe('response');
    expect(body['status']).toBe('completed');
    expect(String(body['id'])).toMatch(/^resp_/);
    const output = body['output'] as unknown[];
    expect(output[0]).toMatchObject({ type: 'message', role: 'assistant' });

    const streamed = await app.inject({
      method: 'POST',
      url: '/v1/responses',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'text/event-stream' },
      payload: { model: MODEL, stream: true, input: 'Say hi.' },
    });
    expect(streamed.statusCode).toBe(200);
    expect(streamed.body).toContain('response.output_text.delta');
    expect(streamed.body).toContain('response.completed');
    expect(streamed.body).toContain('data: [DONE]');
    await app.close();
  });

  it('fails unsupported fields, unknown models, and stateful behavior clearly', async () => {
    const calls: string[] = [];
    const app = await serverWith({ [MODEL]: textProvider('x', calls) });
    const base = { model: MODEL, messages: [{ role: 'user', content: 'hi' }] };

    const temp = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { ...base, temperature: 0.7 },
    });
    expect(temp.statusCode).toBe(400);
    expect(JSON.parse(temp.body)).toEqual({
      error: {
        message: 'unsupported compat field: temperature',
        type: 'UNSUPPORTED_OPTION',
        code: 'UNSUPPORTED_OPTION',
      },
    });

    const unknownModel = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { ...base, model: 'gpt-4o' },
    });
    expect(unknownModel.statusCode).toBe(400);

    const stored = await app.inject({
      method: 'POST',
      url: '/v1/responses',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { model: MODEL, input: 'hi', store: true },
    });
    expect(stored.statusCode).toBe(400);

    const reasoning = await app.inject({
      method: 'POST',
      url: '/v1/responses',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { model: MODEL, input: 'hi', reasoning: { effort: 'low' } },
    });
    expect(reasoning.statusCode).toBe(400);
    expect(calls).toEqual([]);
    await app.close();
  });

  it('does not bypass authentication or hard eligibility', async () => {
    const calls: string[] = [];
    const app = await serverWith({ [MODEL]: textProvider('x', calls) });
    const noAuth = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      payload: { model: MODEL, messages: [{ role: 'user', content: 'hi' }] },
    });
    expect(noAuth.statusCode).toBe(401);

    const badKey = await app.inject({
      method: 'POST',
      url: '/v1/responses',
      headers: { authorization: 'Bearer hmk_invalid' },
      payload: { model: MODEL, input: 'hi' },
    });
    expect(badKey.statusCode).toBe(403);

    // Image content is expressible but not runtime-supported: eligibility fails closed.
    const image = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: {
        model: MODEL,
        messages: [
          {
            role: 'user',
            content: [{ type: 'image_url', image_url: { url: 'https://example.com/a.png' } }],
          },
        ],
      },
    });
    expect(image.statusCode).toBe(422);
    expect(JSON.parse(image.body)).toMatchObject({ error: { code: 'NO_ELIGIBLE_MODEL' } });
    await app.close();
  });

  it('reports the same native candidate as the native endpoint', async () => {
    const calls: string[] = [];
    const app = await serverWith({ [MODEL]: textProvider('same', calls) });
    const native = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: {
        routeRequest: {
          applicationProfile: 'chat',
          policyRef: 'pol_tenant000001',
          messages: [{ role: 'user', content: [{ type: 'text', text: 'same text' }] }],
        } as RouteRequest,
      },
    });
    expect(native.statusCode).toBe(200);
    const nativeBody = JSON.parse(native.body) as { candidateId: string };
    const compat = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { model: MODEL, messages: [{ role: 'user', content: 'same text' }] },
    });
    expect(compat.statusCode).toBe(200);
    expect((JSON.parse(compat.body) as Record<string, unknown>)['heimdall_candidate']).toBe(
      nativeBody.candidateId,
    );
    await app.close();
  });

  it('deduplicates retried compat requests without a second provider call', async () => {
    let calls = 0;
    const provider: CompletionProvider = {
      id: 'counting',
      invoke: async () => {
        calls += 1;
        return {
          actual: { provider: 'test', model: MODEL },
          events: (async function* () {
            yield { attempt: 'att_test000001', seq: 0, kind: 'text', delta: 'hi' } as StreamEvent;
            yield {
              attempt: 'att_test000001',
              seq: 1,
              kind: 'finish',
              reason: 'completed',
            } as StreamEvent;
          })(),
        };
      },
    };
    const app = await serverWith({ [MODEL]: provider });
    const payload = { model: MODEL, messages: [{ role: 'user', content: 'hi' }] };
    const headers = { authorization: `Bearer ${apiKey}`, 'idempotency-key': 'compat-dup' };
    const first = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers,
      payload,
    });
    expect(first.statusCode).toBe(200);
    const second = await app.inject({
      method: 'POST',
      url: '/v1/chat/completions',
      headers,
      payload,
    });
    expect(second.statusCode).toBe(200);
    expect(calls).toBe(1);
    expect(second.body).toBe(first.body);
    await app.close();
  });

  it('aborts the provider on compat client disconnect', async () => {
    let aborted = false;
    const provider: CompletionProvider = {
      id: 'hanging',
      invoke: async (_req, opts) => {
        opts.signal.addEventListener('abort', () => {
          aborted = true;
        });
        return {
          actual: { provider: 'test', model: MODEL },
          events: {
            async *[Symbol.asyncIterator]() {
              yield {
                attempt: 'att_test000001',
                seq: 0,
                kind: 'text',
                delta: 'partial',
              } as StreamEvent;
              await new Promise<void>((_, reject) =>
                opts.signal.addEventListener('abort', () => reject(new Error('aborted')), {
                  once: true,
                }),
              );
            },
          },
        };
      },
    };
    const app = await serverWith({ [MODEL]: provider });
    await app.listen({ port: 0 });
    const address = app.server.address() as { port: number };
    const controller = new AbortController();
    const pending = fetch(`http://127.0.0.1:${address.port}/v1/chat/completions`, {
      method: 'POST',
      headers: {
        authorization: `Bearer ${apiKey}`,
        'content-type': 'application/json',
        accept: 'text/event-stream',
      },
      body: JSON.stringify({
        model: MODEL,
        stream: true,
        messages: [{ role: 'user', content: 'hi' }],
      }),
      signal: controller.signal,
    });
    await new Promise<void>((resolve) => setTimeout(resolve, 500));
    controller.abort();
    try {
      await pending;
    } catch {
      // Expected abort.
    }
    await new Promise<void>((resolve) => setTimeout(resolve, 800));
    expect(aborted).toBe(true);
    await app.close();
    // Real-socket abort with fixed delays plus a full server close; under
    // parallel load this needs more than the 15 s budget. The assertion is that
    // the abort propagated, not the wall-clock time.
  }, 30_000);
});
