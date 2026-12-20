// FE026 prepared-token verification and durable idempotency at the HTTP layer.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createGatewayServer } from '../src/http/server.js';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createCatalogStore, publishStagedCatalog } from '../src/modules/catalog/public.js';
import { createInvocationStore } from '../src/modules/invocation/adapters/postgres.js';
import { invocationStoreDeps } from '../src/modules/invocation/public.js';
import {
  createPreparedToken,
  requestDigestFor,
  toolDigestFor,
} from '../src/modules/routing/public.js';
import { createFeatureCache } from '../src/modules/understanding/public.js';
import type { CandidateProfile, PolicyRule, RouteRequest, TenantId } from '@heimdall/contracts';
import type { JudgeFn } from '../src/modules/understanding/public.js';
import type { CompletionProvider } from '../src/modules/invocation/public.js';
import { readFileSync } from 'node:fs';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const SECRET = 'test-prepared-secret-0123456789';

function loadFixture(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}

function platformRule(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'b', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

function request(): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_tenant000001',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'hello prepared' }] }],
  };
}

function judge(): JudgeFn {
  return (async (_state, questions) => {
    const mapped: Record<string, unknown> = {};
    for (const q of questions) {
      if (q.name === 'intent')
        mapped[q.name] = {
          question: q.name,
          distribution: [{ option: 'bug-fix', probability: 1 }],
        };
      else if (q.name === 'outputCategory')
        mapped[q.name] = { question: q.name, distribution: [{ option: 'code', probability: 1 }] };
      else mapped[q.name] = { question: q.name, probability: q.name === 'continuity' ? 0.8 : 0.5 };
    }
    return {
      ok: true,
      result: { answers: mapped, model: 'j', usage: { inputTokens: 1, outputTokens: 1 } },
    };
  }) as JudgeFn;
}

describePg('prepared token and durable idempotency', () => {
  let pool: pg.Pool;
  let apiKey: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_fe026');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_fe026'), 8);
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
    await access.publishPolicy('ten_fe026000001', 'pol_tenant000001', platformRule(), true);
    const issued = await access.issueApiKey('ten_fe026000001', 'fe026', false);
    if (!issued.ok) throw new Error('key issuance failed');
    apiKey = issued.value.key;
    await publishStagedCatalog(createCatalogStore(pool), loadFixture(), {
      snapshotId: 'rev_snapshot000001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });
  });

  function server(providers: Record<string, CompletionProvider> = {}) {
    const access = createAccessStore(pool);
    const catalog = createCatalogStore(pool);
    return createGatewayServer({
      routeDeps: {
        stores: {
          verifyApiKey: (key: string) => access.verifyApiKey(key),
          getPolicy: (tenant: TenantId, version: string) =>
            access.getPolicy(tenant, version as never),
          latestPolicyVersion: (tenant: TenantId) => access.latestPolicyVersion(tenant),
          getActiveSnapshot: () => catalog.getActiveSnapshot(),
        },
        cache: createFeatureCache({ maxEntries: 10, maxBytes: 1 << 16, ttlMs: 1000 }),
        judge: judge(),
        judgeVersion: 'j:v1',
        classifierEndpoints: {
          regions: ['synthetic-region-1'],
          providers: ['synthetic-hosted-alpha'],
        },
        estimateTokens: (text: string) => Math.ceil(text.length / 4),
        estimateToolTokens: () => 1,
        resolveCandidateInputs: (record: CandidateProfile) => ({
          costs: {
            expectedCost: { currency: 'USD', amount: '0.10' },
            qualityLowerBound: '0.9',
            successRate: '0.999',
          },
          measurements: { qualityLowerBound: '0.9', successRate: '0.999', p99Ms: 100 },
        }),
        allowFixture: true,
      } as never,
      providers,
      preparedTokens: { secret: SECRET, ttlMs: 60_000 },
      invocationStore: invocationStoreDeps(createInvocationStore(pool)),
    });
  }

  it('refuses an unverifiable prepared token instead of trusting its shape', async () => {
    const app = await server();
    const res = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: { preparedToken: 'dec_looks_valid_but_is_not_signed' },
    });
    expect(res.statusCode).toBe(410);
    expect(res.body).toContain('STALE_PREPARED_ROUTE');
    await app.close();
  });

  it('refuses a tampered token and a wrong-tenant token', async () => {
    const app = await server();
    const token = createPreparedToken({
      tenantId: 'ten_fe026000001' as TenantId,
      decisionId: 'dec_x' as never,
      candidateId: 'cand_synthalpha01' as never,
      policyVersion: 'pol_tenant000001' as never,
      catalogRevision: 'rev_snapshot000001' as never,
      requestDigest: requestDigestFor(request().messages),
      toolDigest: toolDigestFor([]),
      nowMs: Date.now(),
      secret: SECRET,
    });
    const tampered = `${token.split('.')[0]}.deadbeefsignature`;
    const bad = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: { preparedToken: tampered, routeRequest: request() },
    });
    expect(bad.statusCode).toBe(410);

    const wrongTenant = createPreparedToken({
      tenantId: 'ten_other000001' as TenantId,
      decisionId: 'dec_x' as never,
      candidateId: 'cand_synthalpha01' as never,
      policyVersion: 'pol_tenant000001' as never,
      catalogRevision: 'rev_snapshot000001' as never,
      requestDigest: requestDigestFor(request().messages),
      toolDigest: toolDigestFor([]),
      nowMs: Date.now(),
      secret: SECRET,
    });
    const crossTenant = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: { preparedToken: wrongTenant, routeRequest: request() },
    });
    expect(crossTenant.statusCode).toBe(403);
    await app.close();
  });

  it('refuses a stale (expired) token', async () => {
    const app = await server();
    const expired = createPreparedToken({
      tenantId: 'ten_fe026000001' as TenantId,
      decisionId: 'dec_x' as never,
      candidateId: 'cand_synthalpha01' as never,
      policyVersion: 'pol_tenant000001' as never,
      catalogRevision: 'rev_snapshot000001' as never,
      requestDigest: requestDigestFor(request().messages),
      toolDigest: toolDigestFor([]),
      nowMs: Date.now() - 10 * 60 * 1000,
      ttlMs: 1000,
      secret: SECRET,
    });
    const res = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${apiKey}`, accept: 'application/json' },
      payload: { preparedToken: expired, routeRequest: request() },
    });
    expect(res.statusCode).toBe(410);
    await app.close();
  });

  it('records a durable claim and rejects a conflicting payload', async () => {
    const provider: CompletionProvider = {
      id: 'ok',
      invoke: async () => ({
        actual: { provider: 'test', model: 'cand_synthalpha01' },
        events: (async function* () {
          yield { attempt: 'att_00000001' as never, seq: 0, kind: 'text', delta: 'hi' } as never;
          yield {
            attempt: 'att_00000001' as never,
            seq: 1,
            kind: 'finish',
            reason: 'completed',
          } as never;
        })(),
      }),
    };
    const app = await server({ cand_synthalpha01: provider });
    const first = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: {
        authorization: `Bearer ${apiKey}`,
        accept: 'application/json',
        'idempotency-key': 'durable-1',
      },
      payload: { routeRequest: request() },
    });
    expect(first.statusCode).toBe(200);

    // A conflicting payload under the same key is refused by the durable store.
    const conflict = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: {
        authorization: `Bearer ${apiKey}`,
        accept: 'application/json',
        'idempotency-key': 'durable-1',
      },
      payload: {
        routeRequest: {
          ...request(),
          messages: [{ role: 'user', content: [{ type: 'text', text: 'different' }] }],
        },
      },
    });
    expect(conflict.statusCode).toBe(409);
    await app.close();
  });
});
