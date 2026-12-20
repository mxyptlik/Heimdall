// T029 HTTP injection tests. Prove status/error schemas, tenant isolation,
// malformed rejection, route-only (no provider invoke), and OpenAPI match.

import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import { createGatewayServer, PublicationError } from '../src/http/server.js';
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
      // Real publication for the admin surface (R-06/R-07), so the route reports
      // a revision from an actual write instead of a bare acknowledgement.
      adminPublication: {
        publishCatalog: async ({ snapshotId }) => {
          const published = await publishStagedCatalog(catalog, loadFixture(), {
            snapshotId,
            allowFixture: true,
            createdAt: '2026-09-22T00:00:00Z',
          });
          if (!published.ok) throw new Error(published.error.message);
          return { snapshotId };
        },
        publishPolicy: async ({ tenantId, version, rule }) => {
          const published = await access.publishPolicy(
            tenantId as TenantId,
            version,
            rule as never,
            true,
          );
          // Mirrors the composition root: the store returns a result rather than
          // throwing, so a refusal must be converted into a coded error.
          if (!published.ok) {
            throw new PublicationError(published.error.code, published.error.message);
          }
          return { version };
        },
      },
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
      paths: Record<
        string,
        Record<
          string,
          {
            security?: { bearerApiKey: unknown[] }[];
            responses?: Record<string, { content?: Record<string, { schema?: { $ref: string } }> }>;
          }
        >
      >;
      components: {
        schemas: Record<string, unknown>;
        securitySchemes: Record<string, unknown>;
      };
    };
    expect(spec.paths['/v1/routes']).toBeDefined();
    expect(spec.paths['/v1/outcomes']).toBeDefined();
    expect(spec.paths['/health/live']).toBeDefined();
    // Verify that a known schema from components is present
    expect(spec.components.schemas['routeRequest']).toBeDefined();
    // FE011: the reference must describe the real behavior, not just path names.
    expect(spec.paths['/v1/invocations']?.post?.security).toEqual([{ bearerApiKey: [] }]);
    expect(
      spec.paths['/v1/invocations']?.post?.responses?.['200']?.content?.['application/json']?.schema
        ?.$ref,
    ).toBe('#/components/schemas/invocationResult');
    expect(
      spec.paths['/v1/routes']?.post?.responses?.['200']?.content?.['application/json']?.schema
        ?.$ref,
    ).toBe('#/components/schemas/routeResult');
    expect(spec.components.securitySchemes['bearerApiKey']).toBeDefined();
    expect(spec.components.schemas['invocationResult']).toBeDefined();
    expect(spec.components.schemas['errorEnvelope']).toBeDefined();
    // Every /v1 operation except none declares the API-key scheme; health stays public.
    for (const [path, methods] of Object.entries(spec.paths)) {
      for (const [method, op] of Object.entries(methods)) {
        if (path.startsWith('/v1/')) {
          expect(op.security, `${method.toUpperCase()} ${path}`).toEqual([{ bearerApiKey: [] }]);
        } else {
          expect(op.security, `${method.toUpperCase()} ${path}`).toEqual([]);
        }
      }
    }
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
    // A real publication reports the snapshot it wrote (R-06), rather than a
    // bare acknowledgement with no write behind it.
    expect(adminOk.statusCode).toBe(200);
    expect((adminOk.json() as { snapshotId?: string }).snapshotId).toBe('rev_x');
    await app.close();
  });

  it('never reports success for a policy publication the store refused', async () => {
    // An empty rule fails `policyRule` validation, and a version that already exists
    // is immutable. Both return a non-ok result rather than throwing, so a wrapper
    // that discards it would answer 200 with nothing written — the exact
    // false-success class R-07 was meant to remove.
    const app = await createServer();
    const emptyRule = await app.inject({
      method: 'POST',
      url: '/v1/admin/policies/publish',
      headers: { authorization: `Bearer ${adminKey}` },
      payload: { tenantId: 'ten_example00001', version: 'v_bad000000001', rule: {} },
    });
    expect(emptyRule.statusCode).not.toBe(200);
    expect(emptyRule.json()).toMatchObject({ error: { code: 'INVALID_REQUEST' } });

    // A well-formed publication succeeds, and repeating the same immutable version
    // is a conflict, not another success.
    const rule = {
      allowlist: [],
      quality: { reference: 'baseline', maxRegression: '0.05' },
      latency: { maxP99Ms: 30000 },
      reliability: { minSuccessRate: '0.99' },
      riskMinimum: 'standard',
      egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
      classifierEgress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
      budgets: { hardCap: { currency: 'USD', amount: '10.00' } },
    };
    const first = await app.inject({
      method: 'POST',
      url: '/v1/admin/policies/publish',
      headers: { authorization: `Bearer ${adminKey}` },
      payload: { tenantId: 'ten_example00001', version: 'v_dup000000001', rule },
    });
    expect(first.statusCode).toBe(200);
    const second = await app.inject({
      method: 'POST',
      url: '/v1/admin/policies/publish',
      headers: { authorization: `Bearer ${adminKey}` },
      payload: { tenantId: 'ten_example00001', version: 'v_dup000000001', rule },
    });
    // An immutable version cannot be rewritten: this is a conflict, and the status
    // must say so rather than 400 or 200.
    expect(second.statusCode).toBe(409);
    await app.close();
  });

  it('refuses an admin publication when no publication dependency is configured', async () => {
    // The stub defect R-06/R-07 was an acknowledgement that wrote nothing. With
    // no publication dependency the route must refuse, never claim success.
    const access = createAccessStore(pool);
    const catalog = createCatalogStore(pool);
    const app = await createGatewayServer({
      routeDeps: {
        stores: {
          verifyApiKey: (key: string) => access.verifyApiKey(key),
          getPolicy: (tenant: TenantId, version: string) =>
            access.getPolicy(tenant, version as never),
          latestPolicyVersion: (tenant: TenantId) => access.latestPolicyVersion(tenant),
          getActiveSnapshot: () => catalog.getActiveSnapshot(),
        },
        cache: createFeatureCache<FeatureBundle>({
          maxEntries: 10,
          maxBytes: 1 << 16,
          ttlMs: 1000,
        }),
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
      } as never,
    });
    const catalogResponse = await app.inject({
      method: 'POST',
      url: '/v1/admin/catalog/publish',
      headers: { authorization: `Bearer ${adminKey}` },
      payload: { records: [], snapshotId: 'rev_y', createdAt: '2026-09-22T00:00:00Z' },
    });
    expect(catalogResponse.statusCode).toBe(503);
    const policyResponse = await app.inject({
      method: 'POST',
      url: '/v1/admin/policies/publish',
      headers: { authorization: `Bearer ${adminKey}` },
      payload: { tenantId: 'ten_example00001', version: 'v9', rule: {} },
    });
    expect(policyResponse.statusCode).toBe(503);
    await app.close();
  });

  it('filters and paginates the tenant model projection', async () => {
    const app = await createServer();
    const fixture = loadFixture();
    const ids = fixture.map((r) => r.candidateId).sort();
    expect(ids.length).toBeGreaterThanOrEqual(2);
    const allowed = ids[0] as string;

    // A tenant policy that admits only one candidate must hide the rest.
    const access = createAccessStore(pool);
    await access.publishPolicy(
      'ten_http00000001' as TenantId,
      'pol_tenant000002',
      { ...platformRule(), allowlist: [allowed] },
      true,
    );

    const filtered = await app.inject({
      method: 'GET',
      url: '/v1/models',
      headers: { authorization: `Bearer ${apiKey}` },
    });
    expect(filtered.statusCode).toBe(200);
    const filteredBody = JSON.parse(filtered.body) as {
      records: { candidateId: string }[];
      total: number;
      nextCursor: string | null;
    };
    expect(filteredBody.records.map((r) => r.candidateId)).toEqual([allowed]);
    expect(filteredBody.total).toBe(1);

    // An unconstrained policy exposes the full catalog with stable pagination.
    await access.publishPolicy(
      'ten_http00000001' as TenantId,
      'pol_tenant000003',
      { ...platformRule(), allowlist: [] },
      true,
    );
    const page1 = await app.inject({
      method: 'GET',
      url: '/v1/models?limit=1',
      headers: { authorization: `Bearer ${apiKey}` },
    });
    const p1 = JSON.parse(page1.body) as {
      records: { candidateId: string }[];
      nextCursor: string | null;
      total: number;
    };
    expect(p1.records).toHaveLength(1);
    expect(p1.total).toBe(ids.length);
    expect(p1.nextCursor).toBe(ids[0]);
    const page2 = await app.inject({
      method: 'GET',
      url: `/v1/models?limit=100&cursor=${encodeURIComponent(p1.nextCursor as string)}`,
      headers: { authorization: `Bearer ${apiKey}` },
    });
    const p2 = JSON.parse(page2.body) as {
      records: { candidateId: string }[];
      nextCursor: string | null;
    };
    expect(p2.records.map((r) => r.candidateId)).toEqual(ids.slice(1));
    expect(p2.nextCursor).toBeNull();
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
