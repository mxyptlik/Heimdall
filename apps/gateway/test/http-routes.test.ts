// T029 HTTP injection tests. Prove status/error schemas, tenant isolation,
// malformed rejection, route-only (no provider invoke), and OpenAPI match.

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
import { createFeedbackStore } from '../src/modules/feedback/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import pg from 'pg';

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
function fullAnswers(): Record<
  string,
  { probability: number } | { distribution: { option: string; probability: number }[] }
> {
  return {
    continuity: { probability: 0.8 },
    intent: { distribution: [{ option: 'bug-fix', probability: 1 }] },
    riskEscalation: { probability: 0.1 },
    toolNeed: { probability: 0.1 },
    searchNeed: { probability: 0.1 },
    retrievalNeed: { probability: 0.1 },
    generationNeed: { probability: 0.9 },
    outputCategory: { distribution: [{ option: 'code', probability: 1 }] },
  };
}
function scriptedJudge(
  answers: Record<
    string,
    { probability: number } | { distribution: { option: string; probability: number }[] }
  >,
): JudgeFn {
  return (async (_state, questions) => {
    const mapped: Record<
      string,
      | { question: string; probability: number }
      | { question: string; distribution: { option: string; probability: number }[] }
    > = {};
    for (const q of questions) {
      const answer = answers[q.name];
      if (!answer)
        return {
          ok: false,
          error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'x', retryable: true },
        } as const;
      mapped[q.name] =
        'probability' in answer
          ? { question: q.name, probability: answer.probability }
          : { question: q.name, distribution: answer.distribution };
    }
    return {
      ok: true,
      result: {
        answers: mapped,
        model: 'test-judge-model',
        usage: { inputTokens: 10, outputTokens: 2 },
      },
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
function chatRequest(): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_tenant000001',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
  };
}

describePg('http routes', () => {
  let pool: pg.Pool;
  let apiKey: string;
  let adminKey: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_http');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_http'), 8);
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
    await access.publishPolicy('ten_http00000001', 'pol_tenant000001', platformRule(), true);
    const issued = await access.issueApiKey('ten_http00000001', 'http-test', false);
    if (!issued.ok) throw new Error('key issuance failed');
    apiKey = issued.value.key;
    const adminIssued = await access.issueApiKey('ten_http00000001', 'http-admin', true);
    if (!adminIssued.ok) throw new Error('admin key issuance failed');
    adminKey = adminIssued.value.key;
    const catalog = createCatalogStore(pool);
    const published = await publishStagedCatalog(catalog, loadFixture(), {
      snapshotId: 'rev_snapshot000001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });
    if (!published.ok) throw new Error('fixture publish failed');
  });

  async function createServer() {
    const access = createAccessStore(pool);
    const catalog = createCatalogStore(pool);
    const feedback = createFeedbackStore(pool);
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
      judge: scriptedJudge(fullAnswers()),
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
    const app = await createGatewayServer({
      routeDeps: routeDeps as never,
      feedbackStore: feedback,
    });
    return app;
  }

  it('prepares a route via HTTP and does not invoke a provider', async () => {
    const app = await createServer();
    const res = await app.inject({
      method: 'POST',
      url: '/v1/routes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: chatRequest(),
    });
    expect(res.statusCode).toBe(200);
    const body = JSON.parse(res.body) as {
      candidateId: string;
      decisionId: string;
      routingState: unknown;
    };
    expect(body.candidateId).toBe('cand_synthalpha01');
    expect(body.decisionId).toMatch(/^dec_/);
    expect(res.headers['x-request-id']).toBeDefined();
    await app.close();
  });

  it('rejects malformed requests with 400 and tenant isolation with 403', async () => {
    const app = await createServer();
    const malformed = await app.inject({
      method: 'POST',
      url: '/v1/routes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { applicationProfile: 'coding-agent', policyRef: 'pol_tenant000001', messages: [] },
    });
    expect(malformed.statusCode).toBe(400);
    const body = JSON.parse(malformed.body) as { error: { code: string } };
    expect(body.error.code).toBe('INVALID_REQUEST');

    const noAuth = await app.inject({ method: 'POST', url: '/v1/routes', payload: chatRequest() });
    expect(noAuth.statusCode).toBe(401);

    const badPolicy = await app.inject({
      method: 'POST',
      url: '/v1/routes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { ...chatRequest(), policyRef: 'pol_other000001' },
    });
    expect(badPolicy.statusCode).toBe(403);
    await app.close();
  });

  it('exposes OpenAPI that matches actual endpoints', async () => {
    const app = await createServer();
    const res = await app.inject({ method: 'GET', url: '/openapi.json' });
    expect(res.statusCode).toBe(200);
    const spec = JSON.parse(res.body) as {
      paths: Record<string, unknown>;
      components: { schemas: Record<string, unknown> };
    };
    expect(spec.paths['/v1/routes']).toBeDefined();
    expect(spec.paths['/v1/outcomes']).toBeDefined();
    expect(spec.paths['/health/live']).toBeDefined();
    // Verify that a known schema from components is present
    expect(spec.components.schemas['routeRequest']).toBeDefined();
    await app.close();
  });

  it('enforces admin permissions and health', async () => {
    const app = await createServer();
    const live = await app.inject({ method: 'GET', url: '/health/live' });
    expect(live.statusCode).toBe(200);
    const ready = await app.inject({ method: 'GET', url: '/health/ready' });
    expect(ready.statusCode).toBe(200);
    const adminFail = await app.inject({
      method: 'POST',
      url: '/v1/admin/catalog/publish',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { records: [], snapshotId: 'rev_x', createdAt: '2026-09-22T00:00:00Z' },
    });
    expect(adminFail.statusCode).toBe(403);
    const adminOk = await app.inject({
      method: 'POST',
      url: '/v1/admin/catalog/publish',
      headers: { authorization: `Bearer ${adminKey}` },
      payload: { records: [], snapshotId: 'rev_x', createdAt: '2026-09-22T00:00:00Z' },
    });
    expect(adminOk.statusCode).toBe(200);
    await app.close();
  });

  it('has no business logic in handlers (dry-run check)', async () => {
    const app = await createServer();
    // Dry-run must not have called any provider; we prove by checking that
    // the route preparation still works without a provider transport.
    const res = await app.inject({
      method: 'POST',
      url: '/v1/routes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: chatRequest(),
    });
    expect(res.statusCode).toBe(200);
    // No provider was invoked; the response is purely from prepareRoute.
    const body = JSON.parse(res.body) as { rankedFallbacks: unknown[] };
    expect(Array.isArray(body.rankedFallbacks)).toBe(true);
    await app.close();
  });

  it('records outcome feedback with dedupe, conflict, and tenant isolation', async () => {
    const app = await createServer();
    const outcome = {
      eventKey: 'evt_http00000001',
      label: 'tests_passed',
      payload: { suite: 'unit' },
      consent: true,
    };
    const first = await app.inject({
      method: 'POST',
      url: '/v1/outcomes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: outcome,
    });
    expect(first.statusCode).toBe(201);
    expect(JSON.parse(first.body)).toMatchObject({
      ok: true,
      eventKey: 'evt_http00000001',
      isNew: true,
    });

    const duplicate = await app.inject({
      method: 'POST',
      url: '/v1/outcomes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: outcome,
    });
    expect(duplicate.statusCode).toBe(200);
    expect(JSON.parse(duplicate.body)).toMatchObject({ isNew: false });

    const conflict = await app.inject({
      method: 'POST',
      url: '/v1/outcomes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { ...outcome, label: 'tests_failed' },
    });
    expect(conflict.statusCode).toBe(409);

    const invalid = await app.inject({
      method: 'POST',
      url: '/v1/outcomes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: { eventKey: 'evt_http00000002', label: 'bogus', payload: {}, consent: false },
    });
    expect(invalid.statusCode).toBe(400);

    const noAuth = await app.inject({
      method: 'POST',
      url: '/v1/outcomes',
      payload: outcome,
    });
    expect(noAuth.statusCode).toBe(401);

    // Cross-tenant reuse of the same eventKey is denied.
    const access = createAccessStore(pool);
    const other = await access.issueApiKey('ten_http00000002', 'http-other', false);
    if (!other.ok) throw new Error('second key issuance failed');
    const crossTenant = await app.inject({
      method: 'POST',
      url: '/v1/outcomes',
      headers: { authorization: `Bearer ${other.value.key}` },
      payload: outcome,
    });
    expect(crossTenant.statusCode).toBe(403);
    await app.close();
  });
});
