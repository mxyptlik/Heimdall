// T027 acceptance: end-to-end keyless routes through real module interfaces;
// fixed snapshots reproduce decisions; stores are read once; ranking stays
// pure (proven by stub-store runs plus the boundary rule).
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import pg from 'pg';
import type { CandidateProfile, PolicyRule, RouteRequest, TenantId } from '@heimdall/contracts';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createCatalogStore, publishStagedCatalog } from '../src/modules/catalog/public.js';
import { createFeatureCache } from '../src/modules/understanding/public.js';
import {
  PLATFORM_TENANT,
  prepareRoute,
  type CandidateInputs,
  type RouteServiceDeps,
  type RouteStores,
} from '../src/modules/routing/public.js';
import type { FeatureBundle, JudgeFn } from '../src/modules/understanding/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

let pool: pg.Pool;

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
  calls: { count: number },
): JudgeFn {
  return (async (_state, questions) => {
    calls.count += 1;
    const mapped: Record<
      string,
      | { question: string; probability: number }
      | { question: string; distribution: { option: string; probability: number }[] }
    > = {};
    for (const question of questions) {
      const answer = answers[question.name];
      if (!answer) {
        return {
          ok: false,
          error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'x', retryable: true },
        } as const;
      }
      mapped[question.name] =
        'probability' in answer
          ? { question: question.name, probability: answer.probability }
          : { question: question.name, distribution: answer.distribution };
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

function candidateInputs(
  records: CandidateProfile[],
): (record: CandidateProfile) => CandidateInputs | undefined {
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

describePg('route preparation', () => {
  let apiKey: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_routing');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_routing'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const access = createAccessStore(pool);
    await access.publishPolicy(
      PLATFORM_TENANT as TenantId,
      'pol_platform0001',
      platformRule(),
      true,
    );
    await access.publishPolicy('ten_route000001', 'pol_tenant000001', platformRule(), true);
    const issued = await access.issueApiKey('ten_route000001', 'route-test', false);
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

  function deps(calls: { count: number }, newId?: () => string): RouteServiceDeps {
    let counter = 0;
    return {
      stores: {
        verifyApiKey: (key: string) => createAccessStore(pool).verifyApiKey(key),
        getPolicy: (tenant, version) => createAccessStore(pool).getPolicy(tenant, version),
        latestPolicyVersion: (tenant) => createAccessStore(pool).latestPolicyVersion(tenant),
        getActiveSnapshot: () => createCatalogStore(pool).getActiveSnapshot(),
      },
      cache: createFeatureCache<FeatureBundle>({
        maxEntries: 100,
        maxBytes: 1 << 20,
        ttlMs: 60000,
      }),
      judge: scriptedJudge(fullAnswers(), calls),
      classifierEndpoints: {
        regions: ['synthetic-region-1'],
        providers: ['synthetic-hosted-alpha'],
      },
      judgeVersion: 'test-judge:v1',
      estimateTokens: (text: string) => Math.ceil(text.length / 4),
      estimateToolTokens: (def) => JSON.stringify(def).length,
      resolveCandidateInputs: candidateInputs(loadFixture()),
      ...(newId ? { newId } : {}),
      allowFixture: true,
    };
  }

  it('prepares an initial coding route end to end', async () => {
    const calls = { count: 0 };
    const result = await prepareRoute({ request: chatRequest(), apiKey }, deps(calls));
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.route.candidateId).toBe('cand_synthalpha01');
    expect(result.route.decisionId).toMatch(/^dec_[A-Za-z0-9_-]{8,96}$/);
    expect(result.route.routingState.priorCandidate).toBe('cand_synthalpha01');
    expect(result.route.routingState.parentRevision).toBeTruthy();
    expect(result.route.reasonCodes).toContain('model_selected');
    expect(result.route.dependencyVersions).toMatchObject({
      policy: 'pol_tenant000001',
      catalog: 'rev_snapshot000001',
      classifier: 'test-judge:v1',
    });
    expect(result.route.retention).toMatchObject({ retained: false });
    expect(calls.count).toBe(1);
  });

  it('retains the model across a continuing task', async () => {
    const calls = { count: 0 };
    const first = await prepareRoute({ request: chatRequest(), apiKey }, deps(calls));
    expect(first.ok).toBe(true);
    if (!first.ok) return;
    const second = await prepareRoute(
      {
        request: { ...chatRequest(), routingState: first.route.routingState },
        apiKey,
      },
      deps(calls),
    );
    expect(second.ok).toBe(true);
    if (!second.ok) return;
    expect(second.route.candidateId).toBe('cand_synthalpha01');
    expect(second.route.reasonCodes).toContain('model_retained');
    expect(second.route.retention).toMatchObject({ retained: true });
  });

  it('reproduces decisions from fixed snapshots modulo identifiers', async () => {
    const calls = { count: 0 };
    let counter = 0;
    const detId = (): string => String(++counter).padStart(16, '0');
    const first = await prepareRoute({ request: chatRequest(), apiKey }, deps(calls, detId));
    const second = await prepareRoute({ request: chatRequest(), apiKey }, deps(calls, detId));
    expect(first.ok && second.ok).toBe(true);
    if (!first.ok || !second.ok) return;
    const { decisionId: _a, routingState: stateA, ...restA } = first.route;
    const { decisionId: _b, routingState: stateB, ...restB } = second.route;
    expect(restA).toEqual(restB);
    expect(stateA.parentRevision).not.toBe(stateB.parentRevision);
    expect(stateA.priorCandidate).toBe(stateB.priorCandidate);
    expect(stateA.objective).toBe(stateB.objective);
  });

  it('reads each snapshot exactly once per preparation', async () => {
    const counts = { policy: 0, snapshot: 0, latest: 0 };
    const access = createAccessStore(pool);
    const catalog = createCatalogStore(pool);
    const calls = { count: 0 };
    const base = deps(calls);
    const result = await prepareRoute(
      { request: chatRequest(), apiKey },
      {
        ...base,
        stores: {
          ...base.stores,
          getPolicy: async (tenant, version) => {
            counts.policy += 1;
            return access.getPolicy(tenant, version);
          },
          latestPolicyVersion: async (tenant) => {
            counts.latest += 1;
            return access.latestPolicyVersion(tenant);
          },
          getActiveSnapshot: async () => {
            counts.snapshot += 1;
            return catalog.getActiveSnapshot();
          },
        },
      },
    );
    expect(result.ok).toBe(true);
    expect(counts).toEqual({ policy: 2, snapshot: 1, latest: 1 });
  });

  it('labels classifier degradation instead of hiding it', async () => {
    const calls = { count: 0 };
    const base = deps(calls);
    const failing = {
      ...base,
      judge: (async () => ({
        ok: false,
        error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'down', retryable: true },
      })) as unknown as typeof base.judge,
    };
    const result = await prepareRoute({ request: chatRequest(), apiKey }, failing);
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.route.reasonCodes).toContain('classifier_degraded');
    expect(result.route.reasonCodes).toContain('continuity_uncertain');
  });

  it('rejects unknown keys, versions, and malformed requests', async () => {
    const calls = { count: 0 };
    const badKey = await prepareRoute({ request: chatRequest(), apiKey: 'hmk_nope' }, deps(calls));
    expect(badKey.ok).toBe(false);
    if (badKey.ok) return;
    expect(badKey.error.code).toBe('POLICY_DENIED');

    const badVersion = await prepareRoute(
      { request: { ...chatRequest(), policyRef: 'pol_missing0001' }, apiKey },
      deps(calls),
    );
    expect(badVersion.ok).toBe(false);
    if (badVersion.ok) return;
    expect(badVersion.error.code).toBe('POLICY_DENIED');

    const malformed = await prepareRoute(
      {
        request: { ...chatRequest(), messages: [] as unknown as RouteRequest['messages'] },
        apiKey,
      },
      deps(calls),
    );
    expect(malformed.ok).toBe(false);
    if (malformed.ok) return;
    expect(malformed.error.code).toBe('INVALID_REQUEST');
  });

  it('reports no eligible model and honors strict pins', async () => {
    const calls = { count: 0 };
    const access = createAccessStore(pool);
    await access.publishPolicy(
      'ten_route000001',
      'pol_empty00000001',
      { ...platformRule(), allowlist: ['cand_nonexistent1'] },
      true,
    );
    const empty = await prepareRoute(
      { request: { ...chatRequest(), policyRef: 'pol_empty00000001' }, apiKey },
      deps(calls),
    );
    expect(empty.ok).toBe(false);
    if (empty.ok) return;
    expect(empty.error.code).toBe('NO_ELIGIBLE_MODEL');

    const strict = await prepareRoute(
      {
        request: {
          ...chatRequest(),
          modelPin: { candidate: 'cand_synthbeta002', allowFallback: false },
        },
        apiKey,
      },
      deps(calls),
    );
    expect(strict.ok).toBe(false);
    if (strict.ok) return;
    expect(strict.error.code).toBe('POLICY_DENIED');
  });
});
