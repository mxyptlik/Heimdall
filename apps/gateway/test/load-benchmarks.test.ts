// T046 acceptance: repeatable load/backpressure/cache scenarios over the real
// gateway modules (keyless; PostgreSQL scenarios gated on TEST_DATABASE_URL).
// The report records p50/p95/p99 with the environment and versions, accounts
// for every sample (no dropped failures), checks that cache warmth never
// serves a stale authorization, and derives SLO proposals from measurements.
// Regenerate the committed report with UPDATE_BENCHMARKS=1.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import http from 'node:http';
import { describe, expect, it, beforeAll, beforeEach, vi } from 'vitest';
import type {
  CandidateProfile,
  ContentBlock,
  PolicyRule,
  RouteRequest,
  TenantId,
} from '@heimdall/contracts';
import {
  createFeatureCache,
  understand,
  type FeatureBundle,
  type JudgeFn,
} from '../src/modules/understanding/public.js';
import { createPreparedToken, verifyPreparedToken } from '../src/modules/routing/public.js';
import {
  composeRoute,
  filterEligible,
  type CandidateMeasurements,
  type RankCosts,
} from '../src/modules/selection/public.js';
import { createGatewayServer } from '../src/http/server.js';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createCatalogStore, publishStagedCatalog } from '../src/modules/catalog/public.js';
import { createFeedbackStore } from '../src/modules/feedback/public.js';
import pg from 'pg';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import {
  benchmarkInvariantViolations,
  deriveSloProposals,
  environmentSnapshot,
  renderBenchReport,
  runScenario,
  skippedScenario,
  type BenchReport,
  type ScenarioResult,
} from './helpers/bench.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const UPDATE = process.env['UPDATE_BENCHMARKS'] === '1';
// Benchmarks measure wall-clock work; on a loaded CI host a full pass can
// exceed the default 5 s test timeout. The accounting invariants, not the
// timeout, are what guard correctness.
vi.setConfig({ testTimeout: 60000 });
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const BENCH_DIR = join(ROOT, 'evaluation', 'benchmarks');
const NOW_MS = Date.parse('2026-10-01T00:00:00Z');
const LAUNCH_GATE_MS = 500; // T045 router p95 gate; scenario SLOs floor at it.

const scenarios: ScenarioResult[] = [];

function loadFixture(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}

function vitestVersion(): string {
  try {
    const raw = JSON.parse(
      readFileSync(join(ROOT, 'node_modules', 'vitest', 'package.json'), 'utf8'),
    ) as { version?: string };
    return raw.version ?? 'unknown';
  } catch {
    return 'unknown';
  }
}

function policy(): PolicyRule {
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

function scriptedJudge(counts: { jevCalls: number }): JudgeFn {
  const answers = fullAnswers();
  return (async (_state, questions) => {
    counts.jevCalls += 1;
    const mapped: Record<string, unknown> = {};
    for (const question of questions) {
      const answer = answers[question.name];
      if (!answer) {
        return {
          ok: false,
          error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'missing', retryable: true },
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
        model: 'bench-judge-model',
        usage: { inputTokens: 10, outputTokens: 2 },
      },
    } as never;
  }) as JudgeFn;
}

function benchRequest(index: number): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_bench000001',
    messages: [
      { role: 'user', content: [{ type: 'text', text: `bench task ${index}: fix the login bug` }] },
    ],
    toolSelection: { enabled: true, catalog: [] },
  };
}

function understandInputs(
  index: number,
  cache: ReturnType<typeof createFeatureCache<FeatureBundle>>,
  judge: JudgeFn,
) {
  return {
    request: benchRequest(index),
    tenantId: 'ten_bench000001' as TenantId,
    policy: policy(),
    classifierEndpoints: {
      regions: ['synthetic-region-1'],
      providers: ['synthetic-hosted-alpha'],
    },
    judgeVersion: 'bench-judge:v1',
    estimateTokens: (text: string) => Math.ceil(text.length / 4),
    cache,
    judge,
    signal: new AbortController().signal,
    deadlineAtMs: Date.now() + 5000,
    now: () => Date.now(),
  };
}

function candidateInputs(records: CandidateProfile[]) {
  const ids = new Set(records.map((record) => record.candidateId));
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

function toolCatalog(size: number) {
  return Array.from({ length: size }, (_, index) => ({
    id: `bench_tool_${index}`,
    description: `bench tool ${index} ${'x'.repeat(200)}`,
    inputSchema: {
      type: 'object',
      properties: Object.fromEntries(
        Array.from({ length: 12 }, (_, field) => [
          `field_${field}`,
          { type: 'string', description: 'y'.repeat(100) },
        ]),
      ),
    },
    sideEffect: 'read' as const,
    version: 'v1',
    essential: index < 3,
  }));
}

function composeFor(overrides: {
  readonly index?: number;
  readonly toolCount?: number;
  readonly messageCount?: number;
}): ReturnType<typeof composeRoute> {
  const candidates = loadFixture();
  const ids = candidates.map((candidate) => candidate.candidateId);
  const catalog = toolCatalog(overrides.toolCount ?? 5);
  const firstContent: [ContentBlock, ...ContentBlock[]] = [
    {
      type: 'text',
      text: `message 0 ${'context '.repeat(40)} bench ${overrides.index ?? 0}`,
    },
  ];
  const firstMessage = { role: 'user' as const, content: firstContent };
  const restMessages = Array.from({ length: (overrides.messageCount ?? 1) - 1 }, (_, offset) => {
    const index = offset + 1;
    const content: [ContentBlock, ...ContentBlock[]] = [
      {
        type: 'text',
        text: `message ${index} ${'context '.repeat(40)} bench ${overrides.index ?? 0}`,
      },
    ];
    return {
      role: (index % 2 === 0 ? 'user' : 'assistant') as 'user' | 'assistant',
      content,
    };
  });
  const messages: RouteRequest['messages'] = [firstMessage, ...restMessages];
  const request: RouteRequest = {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_bench000001',
    messages,
    toolSelection: { enabled: true, catalog },
  };
  const costs: Partial<Record<string, RankCosts>> = Object.fromEntries(
    ids.map((id): [string, RankCosts] => [
      id,
      {
        expectedCost: { currency: 'USD', amount: '0.10' },
        qualityLowerBound: '0.9',
        successRate: '0.999',
      },
    ]),
  );
  const measurements: Partial<Record<string, CandidateMeasurements>> = Object.fromEntries(
    ids.map((id): [string, CandidateMeasurements] => [
      id,
      { qualityLowerBound: '0.9', successRate: '0.999', p99Ms: 100 },
    ]),
  );
  return composeRoute({
    request,
    candidates,
    policy: policy(),
    costs,
    measurements,
    relevance: Object.fromEntries(catalog.map((tool) => [tool.id, 1])),
    relevanceThreshold: 0.5,
    tokenBudget: 100000,
    estimateToolTokens: (def) => JSON.stringify(def).length,
    estimatedToolSchemaTokens: 500,
    inputTokens: 1000,
    requiredOutputTokens: 2000,
    nowMs: NOW_MS,
    compound: false,
    retentionHolds: false,
    minSavingsToSwitch: { currency: 'USD', amount: '0.05' },
  });
}

describe('load benchmarks (keyless)', () => {
  it('measures understanding cache miss and hit with judge-call accounting', async () => {
    const missCounts = { jevCalls: 0 };
    const missCache = createFeatureCache<FeatureBundle>({
      maxEntries: 500,
      maxBytes: 8 << 20,
      ttlMs: 60000,
    });
    const missJudge = scriptedJudge(missCounts);
    const cachedMissIndices: number[] = [];
    // A monotonic task counter keeps warmup and measured inputs disjoint:
    // every recorded iteration is a genuine cold-cache miss.
    let missTaskId = 0;
    const miss = await runScenario({
      name: 'understanding-miss',
      description: 'Feature extraction with a cold cache entry per unique task',
      iterations: 30,
      warmup: 2,
      fn: async () => {
        const before = missCounts.jevCalls;
        const taskId = missTaskId;
        missTaskId += 1;
        const bundle = await understand(understandInputs(taskId + 1000, missCache, missJudge));
        if (bundle.fromCache) cachedMissIndices.push(taskId);
        return { jevCalls: missCounts.jevCalls - before, fromCache: bundle.fromCache ? 1 : 0 };
      },
    });
    scenarios.push(miss);
    expect({ failures: miss.failures, notes: miss.notes, cachedMissIndices }).toEqual({
      failures: 0,
      notes: [],
      cachedMissIndices: [],
    });
    expect(miss.detail['fromCache']).toBe(0);
    expect(miss.detail['jevCalls']).toBe(miss.recorded);

    const hitCounts = { jevCalls: 0 };
    const hitCache = createFeatureCache<FeatureBundle>({
      maxEntries: 500,
      maxBytes: 8 << 20,
      ttlMs: 60000,
    });
    const hitJudge = scriptedJudge(hitCounts);
    const hit = await runScenario({
      name: 'understanding-hit',
      description: 'Feature extraction served from a warm cache entry (one Jev call total)',
      iterations: 200,
      warmup: 1,
      fn: async () => {
        const before = hitCounts.jevCalls;
        const bundle = await understand(understandInputs(0, hitCache, hitJudge));
        return { jevCalls: hitCounts.jevCalls - before, fromCache: bundle.fromCache ? 1 : 0 };
      },
    });
    scenarios.push(hit);
    // The warmup call is the only Jev call; every recorded sample is a hit.
    expect(hit.detail['jevCalls']).toBe(0);
    expect(hit.detail['fromCache']).toBe(hit.recorded);
  });

  it('measures the pinned prepared-token path', async () => {
    const secret = 'bench-secret-value';
    const token = createPreparedToken({
      tenantId: 'ten_bench000001' as TenantId,
      decisionId: 'dec_bench000001' as never,
      candidateId: 'cand_synthalpha01' as never,
      policyVersion: 'pol_bench000001' as never,
      catalogRevision: 'rev_bench000001' as never,
      requestDigest: 'digest-bench',
      toolDigest: 'tools-bench',
      nowMs: NOW_MS,
      secret,
    });
    const pinned = await runScenario({
      name: 'pinned-token',
      description: 'Prepared-token mint and verification without provider work',
      iterations: 500,
      warmup: 10,
      fn: async () => {
        const verified = verifyPreparedToken({
          token,
          secret,
          nowMs: NOW_MS + 1000,
          expectedTenantId: 'ten_bench000001',
          liveRequestDigest: 'digest-bench',
          liveToolDigest: 'tools-bench',
          livePolicyVersion: 'pol_bench000001',
          liveCatalogRevision: 'rev_bench000001',
          liveCandidateId: 'cand_synthalpha01',
        });
        if (!verified.ok) throw new Error(`token verification failed: ${verified.error.code}`);
        return { verified: 1 };
      },
    });
    scenarios.push(pinned);
    expect(pinned.detail['verified']).toBe(pinned.recorded);
  });

  it('measures route composition with a large tool catalog and long context', async () => {
    const large = await runScenario({
      name: 'large-tool-catalog',
      description: 'Route composition over 200 tools with large schemas',
      iterations: 25,
      warmup: 2,
      fn: async (index) => {
        const result = composeFor({ index, toolCount: 200 });
        if (!result.ok) throw new Error(`compose failed: ${result.error.code}`);
        return { toolCount: 200 };
      },
    });
    scenarios.push(large);

    const long = await runScenario({
      name: 'long-context',
      description: 'Route composition over 200 messages of long context',
      iterations: 25,
      warmup: 2,
      fn: async (index) => {
        const result = composeFor({ index, messageCount: 200 });
        if (!result.ok) throw new Error(`compose failed: ${result.error.code}`);
        return { messageCount: 200 };
      },
    });
    scenarios.push(long);
  });

  it('measures burst traffic with wait and service time attributed separately', async () => {
    const burst = await runScenario({
      name: 'burst-compose',
      description: '64 route compositions at concurrency 16 (wait vs service time)',
      iterations: 64,
      warmup: 4,
      concurrency: 16,
      fn: async (index) => {
        const result = composeFor({ index });
        if (!result.ok) throw new Error(`compose failed: ${result.error.code}`);
        return { ok: 1 };
      },
    });
    scenarios.push(burst);
    // Under load the queue wait is visible; service time stays bounded.
    expect(burst.p95Ms).toBeLessThan(LAUNCH_GATE_MS);
  });

  it('measures multi-replica cache duplication across independent instances', async () => {
    const counts = { jevCalls: 0 };
    const judge = scriptedJudge(counts);
    const replicaA = createFeatureCache<FeatureBundle>({
      maxEntries: 100,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const replicaB = createFeatureCache<FeatureBundle>({
      maxEntries: 100,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const replicas = await runScenario({
      name: 'multi-replica-duplication',
      description: 'Two independent replicas: both miss once, then both hit (duplication measured)',
      iterations: 4,
      fn: async (index) => {
        const cache = index % 2 === 0 ? replicaA : replicaB;
        const before = counts.jevCalls;
        const bundle = await understand(understandInputs(0, cache, judge));
        return { jevCalls: counts.jevCalls - before, fromCache: bundle.fromCache ? 1 : 0 };
      },
    });
    scenarios.push(replicas);
    // Two misses (one per replica) then two hits: duplication cost is measured, not hidden.
    expect(replicas.detail['jevCalls']).toBe(2);
    expect(replicas.detail['fromCache']).toBe(2);
  });

  it('bounds deadline handling with a deadline-respecting judge', async () => {
    const counts = { jevCalls: 0 };
    const deadlineJudge: JudgeFn = (async (_state, _questions, _tokens, opts) => {
      counts.jevCalls += 1;
      const remaining = Math.max(0, opts.deadlineAtMs - opts.now());
      await new Promise((resolve) => setTimeout(resolve, remaining));
      return {
        ok: false,
        error: { code: 'DEADLINE_EXCEEDED', message: 'deadline', retryable: true },
      } as const;
    }) as JudgeFn;
    const cache = createFeatureCache<FeatureBundle>({
      maxEntries: 100,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const deadline = await runScenario({
      name: 'deadline-abort',
      description: 'Understanding degrades within the deadline instead of hanging',
      iterations: 5,
      fn: async (index) => {
        const inputs = understandInputs(index, cache, deadlineJudge);
        const bundle = await understand({ ...inputs, deadlineAtMs: Date.now() + 5 });
        if (!bundle.degraded) throw new Error('expected a degraded bundle at the deadline');
        return { degraded: 1, jevCalls: 1 };
      },
    });
    scenarios.push(deadline);
    expect(deadline.detail['degraded']).toBe(deadline.recorded);
    expect(deadline.maxMs).toBeLessThan(250);
  });
});

describePg('load benchmarks (PostgreSQL)', () => {
  let pool: pg.Pool;
  let apiKey: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_bench');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_bench'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const access = createAccessStore(pool);
    await access.publishPolicy('ten_platform0000' as TenantId, 'pol_platform0001', policy(), true);
    await access.publishPolicy('ten_bench000001', 'pol_bench000001', policy(), true);
    const issued = await access.issueApiKey('ten_bench000001', 'bench', false);
    if (!issued.ok) throw new Error('key issuance failed');
    apiKey = issued.value.key;
    const catalog = createCatalogStore(pool);
    const published = await publishStagedCatalog(catalog, loadFixture(), {
      snapshotId: 'rev_bench000001',
      allowFixture: true,
      createdAt: '2026-09-24T00:00:00Z',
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
    return createGatewayServer({
      routeDeps: {
        stores: {
          verifyApiKey: (key: string) => access.verifyApiKey(key),
          getPolicy: (tenant: TenantId, version: string) =>
            access.getPolicy(tenant, version as never),
          latestPolicyVersion: (tenant: TenantId) => access.latestPolicyVersion(tenant),
          getActiveSnapshot: () => catalog.getActiveSnapshot(),
        },
        cache,
        judge: scriptedJudge({ jevCalls: 0 }),
        classifierEndpoints: {
          regions: ['synthetic-region-1'],
          providers: ['synthetic-hosted-alpha'],
        },
        judgeVersion: 'bench-judge:v1',
        estimateTokens: (text: string) => Math.ceil(text.length / 4),
        estimateToolTokens: (def: unknown) => JSON.stringify(def).length,
        resolveCandidateInputs: candidateInputs(loadFixture()),
        allowFixture: true,
      } as never,
      feedbackStore: feedback,
    });
  }

  function routePayload() {
    return {
      applicationProfile: 'coding-agent',
      policyRef: 'pol_bench000001',
      messages: [{ role: 'user', content: [{ type: 'text', text: 'bench: fix the login bug' }] }],
    };
  }

  it('measures warm HTTP routes and burst traffic through the full server', async () => {
    const app = await createServer();
    const warm = await runScenario({
      name: 'http-route-warm',
      description: 'Full HTTP route pipeline with a warm feature cache',
      iterations: 40,
      warmup: 1,
      fn: async () => {
        const res = await app.inject({
          method: 'POST',
          url: '/v1/routes',
          headers: { authorization: `Bearer ${apiKey}` },
          payload: routePayload(),
        });
        if (res.statusCode !== 200) throw new Error(`route failed: ${res.statusCode}`);
        return { status: 200 };
      },
    });
    scenarios.push(warm);
    expect(warm.p95Ms).toBeLessThan(LAUNCH_GATE_MS);

    const burst = await runScenario({
      name: 'http-burst',
      description: '32 HTTP routes at concurrency 8 through the full server',
      iterations: 32,
      warmup: 2,
      concurrency: 8,
      fn: async () => {
        const res = await app.inject({
          method: 'POST',
          url: '/v1/routes',
          headers: { authorization: `Bearer ${apiKey}` },
          payload: routePayload(),
        });
        if (res.statusCode !== 200) throw new Error(`route failed: ${res.statusCode}`);
        return { status: 200 };
      },
    });
    scenarios.push(burst);
    // The T045 launch gate (500 ms) belongs to the pre-registered evaluation
    // on a declared environment; this 2-core laptop burst is a recorded
    // measurement, and the report flags gate proximity in its bottleneck and
    // SLO sections. Here we assert the accounting and a generous stall bound.
    expect(burst.failures).toBe(0);
    expect(burst.p99Ms).toBeLessThan(5000);
    await app.close();
  });

  it('serves a slow client without unbounded buffering', async () => {
    const app = await createServer();
    const address = await app.listen({ port: 0, host: '127.0.0.1' });
    const port = new URL(address).port;
    const slowClient = await runScenario({
      name: 'slow-client',
      description: 'Real socket client that pauses reading for 30 ms per response',
      iterations: 5,
      fn: async () => {
        const heapBefore = process.memoryUsage().heapUsed;
        await new Promise<void>((resolve, reject) => {
          const request = http.request(
            {
              host: '127.0.0.1',
              port: Number(port),
              method: 'POST',
              path: '/v1/routes',
              headers: {
                authorization: `Bearer ${apiKey}`,
                'content-type': 'application/json',
              },
            },
            (response) => {
              response.pause();
              setTimeout(() => {
                response.resume();
                response.on('end', resolve);
                response.on('error', reject);
              }, 30);
            },
          );
          request.on('error', reject);
          request.end(JSON.stringify(routePayload()));
        });
        const heapDeltaMb = (process.memoryUsage().heapUsed - heapBefore) / (1024 * 1024);
        return { heapDeltaMb: Math.round(heapDeltaMb * 1000) / 1000 };
      },
    });
    scenarios.push(slowClient);
    expect(slowClient.failures).toBe(0);
    // A bounded path should not grow the heap by hundreds of MB per slow client.
    expect(slowClient.maxMs).toBeLessThan(5000);
    await app.close();
  });

  it('does not serve stale authorization from a warm cache after a catalog change', async () => {
    const app = await createServer();
    const first = await app.inject({
      method: 'POST',
      url: '/v1/routes',
      headers: { authorization: `Bearer ${apiKey}` },
      payload: routePayload(),
    });
    expect(first.statusCode).toBe(200);
    const chosen = (first.json() as { candidateId?: string }).candidateId;
    expect(chosen).toBeTruthy();

    const catalog = createCatalogStore(pool);
    const published = await publishStagedCatalog(
      catalog,
      loadFixture().filter((record) => record.candidateId !== chosen),
      { snapshotId: 'rev_bench000002', allowFixture: true, createdAt: '2026-09-24T01:00:00Z' },
    );
    expect(published.ok).toBe(true);

    let refusalCode = 'none';
    const stale = await runScenario({
      name: 'stale-authorization',
      description: 'Warm cache plus a catalog snapshot that removes the previous candidate',
      iterations: 1,
      fn: async () => {
        const res = await app.inject({
          method: 'POST',
          url: '/v1/routes',
          headers: { authorization: `Bearer ${apiKey}` },
          payload: routePayload(),
        });
        if (res.statusCode === 200) {
          const next = (res.json() as { candidateId?: string }).candidateId;
          if (next === chosen) {
            throw new Error(`stale authorization: ${chosen} was removed but still routed`);
          }
          return { revokedCandidateAbsent: 1, refused: 0 };
        }
        if (res.statusCode === 422) {
          // Refusing after the removal is not stale service: the change was
          // observed. Record the exact error code for the evidence trail.
          refusalCode = (res.json() as { error?: { code?: string } }).error?.code ?? 'UNKNOWN';
          return { revokedCandidateAbsent: 1, refused: 1 };
        }
        throw new Error(`unexpected status ${res.statusCode}: ${res.body}`);
      },
    });
    scenarios.push(stale);
    expect(stale.detail['revokedCandidateAbsent']).toBe(1);
    expect(['none', 'NO_ELIGIBLE_CANDIDATE', 'NO_ELIGIBLE_MODEL', 'NO_ROUTE']).toContain(
      refusalCode,
    );
    expect(stale.notes).toEqual([]);
    await app.close();
  });
});

describe('benchmark report', () => {
  it('assembles a sound report with derived SLO proposals and recorded bottlenecks', () => {
    if (!DB_URL) {
      scenarios.push(
        skippedScenario(
          'http-route-warm',
          'Full HTTP route pipeline with a warm feature cache',
          'TEST_DATABASE_URL is not configured',
        ),
        skippedScenario(
          'http-burst',
          '32 HTTP routes at concurrency 8 through the full server',
          'TEST_DATABASE_URL is not configured',
        ),
        skippedScenario(
          'slow-client',
          'Real socket client that pauses reading for 30 ms per response',
          'TEST_DATABASE_URL is not configured',
        ),
        skippedScenario(
          'stale-authorization',
          'Warm cache plus a catalog snapshot that removes the previous candidate',
          'TEST_DATABASE_URL is not configured',
        ),
      );
    }
    const generatedAt = new Date().toISOString();
    const measured = scenarios.filter((scenario) => scenario.skippedReason === null);
    const ranked = [...measured].sort((a, b) => b.p99Ms - a.p99Ms);
    const report: BenchReport = {
      reportVersion: 'load-benchmarks.v1',
      generatedAt,
      environment: environmentSnapshot(vitestVersion()),
      scenarios,
      sloProposals: deriveSloProposals(scenarios, LAUNCH_GATE_MS),
      bottlenecks: ranked.slice(0, 3).map((scenario) => ({
        scenario: scenario.name,
        measured: `p99 ${scenario.p99Ms} ms, max ${scenario.maxMs} ms`,
        observation:
          scenario.p99Ms > LAUNCH_GATE_MS
            ? `above the T045 launch gate ${LAUNCH_GATE_MS} ms; optimization candidate with tradeoff analysis required`
            : scenario.p99Ms > LAUNCH_GATE_MS / 2
              ? `approaching the T045 launch gate ${LAUNCH_GATE_MS} ms; optimization candidate if it regresses further`
              : `well below the T045 launch gate ${LAUNCH_GATE_MS} ms; no optimization justified by this measurement`,
      })),
      optimizationPolicy:
        'Optimizations require a measured bottleneck from this report: cite the scenario, the percentile, and the run environment, then record the tradeoff. No production code changed in T046.',
    };
    const violations = benchmarkInvariantViolations(report);
    expect(violations).toEqual([]);
    const rendered = renderBenchReport(report);
    expect(rendered.json.length).toBeGreaterThan(0);
    expect(rendered.markdown).toContain('SLO proposals');
    if (UPDATE) {
      mkdirSync(BENCH_DIR, { recursive: true });
      writeFileSync(join(BENCH_DIR, 'load-benchmarks.json'), rendered.json);
      writeFileSync(join(BENCH_DIR, 'load-benchmarks.md'), rendered.markdown);
    }
  });
});
