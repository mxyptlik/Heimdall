// Read-only, keyless review probes. Run after pnpm typecheck from repository root:
// node docs/reviews/reproduce-review.mjs
// Prints observed behavior; does not assert that defective behavior is correct.
import fs from 'node:fs';
import { invokeRoute } from '../../apps/gateway/dist/modules/invocation/application/coordinator.js';
import { rankCandidates } from '../../apps/gateway/dist/modules/selection/domain/ranking.js';
import { filterEligible } from '../../apps/gateway/dist/modules/selection/domain/eligibility.js';
import { resolvePolicy } from '../../apps/gateway/dist/modules/access/domain/policy.js';
import { selectTools } from '../../apps/gateway/dist/modules/tool-selection/domain/select.js';
import { BoundedCache } from '../../apps/gateway/dist/platform/cache.js';
import { understand } from '../../apps/gateway/dist/modules/understanding/application/understanding.js';
import { createFeatureCache } from '../../apps/gateway/dist/modules/understanding/application/cache.js';
import { publishStagedCatalog } from '../../apps/gateway/dist/modules/catalog/application/publish.js';
import { makeError } from '../../packages/contracts/dist/index.js';

const out = [];
const note = (id, observed) => out.push({ id, observed });
const money = (amount) => ({ currency: 'USD', amount });
const profiles = JSON.parse(
  fs.readFileSync(
    new URL('../../data/catalog/synthetic-profiles.v1.json', import.meta.url),
    'utf8',
  ),
);
const profile = (Array.isArray(profiles) ? profiles : (profiles.records ?? profiles.profiles))[0];
const policy = {
  allowlist: [],
  quality: { reference: 'baseline', maxRegression: '0.05' },
  latency: { maxP99Ms: 30000 },
  reliability: { minSuccessRate: '0.9' },
  riskMinimum: 'standard',
  egress: profile.endpoints,
  classifierEgress: { regions: ['allowed'], providers: ['allowed'] },
  budgets: { hardCap: money('100') },
};
const request = {
  applicationProfile: 'coding-agent',
  policyRef: 'pol_test000001',
  messages: [{ role: 'user', content: [{ type: 'text', text: 'Continue fixing the parser.' }] }],
};
const candidate = (id) => ({
  candidateId: id,
  model: id,
  capability: { ...profile, candidate: id },
});
const inputs = (providers) => ({
  ranked: Object.keys(providers).map(candidate),
  policy,
  tools: [],
  messages: request.messages,
  tokenNeeds: { inputTokens: 100, toolSchemaTokens: 0, requiredOutputTokens: 100 },
  ledger: {
    hardCap: money('10'),
    reservedActive: money('0'),
    confirmedTotal: money('0'),
    uncertainTotal: money('0'),
  },
  attemptCostBound: () => money('1'),
  providers,
  maxAttempts: 3,
  maxSameModelRetries: 0,
  mode: 'internal',
  deadlineAtMs: Date.now() + 2000,
  now: Date.now,
  signal: new AbortController().signal,
  attemptId: 'att_review00001',
});
const event = (kind, rest = {}) => ({ attempt: 'att_review00001', seq: 0, kind, ...rest });
const finish = event('finish', { reason: 'completed' });
const calls = [];
const provider = (id, events) => ({
  id,
  invoke: async (req) => {
    calls.push({ id, maxOutputTokens: req.maxOutputTokens ?? null });
    return {
      actual: { provider: id, model: id },
      events: (async function* () {
        for (const e of events) yield e;
      })(),
    };
  },
});
const a = 'cand_review0001',
  b = 'cand_review0002';

const recovery = await invokeRoute(
  inputs({
    [a]: provider(a, [
      event('text', { delta: 'already committed' }),
      event('error', { error: makeError('PROVIDER_UNAVAILABLE', 'fail') }),
    ]),
    [b]: provider(b, [finish]),
  }),
);
note('R01', {
  status: recovery.status,
  selected: recovery.candidateId,
  calls: [...calls],
  returnedText: recovery.events?.filter((e) => e.kind === 'text'),
});

const stalled = {
  id: 'stalled',
  invoke: async (_, { signal }) => {
    await new Promise((resolve) => setTimeout(resolve, 80));
    note('R02-provider-signal', { abortedAfter80ms: signal.aborted });
    return {
      actual: { provider: a, model: a },
      events: (async function* () {
        yield finish;
      })(),
    };
  },
};
const start = Date.now();
const timeoutResult = await invokeRoute({ ...inputs({ [a]: stalled }), deadlineAtMs: start + 10 });
note('R02', { elapsedMs: Date.now() - start, deadlineMs: 10, status: timeoutResult.status });

try {
  await invokeRoute(
    inputs({
      [a]: {
        id: a,
        invoke: async () => ({
          actual: { provider: a, model: a },
          events: (async function* () {
            yield event('text', { delta: 'prefix' });
            throw Error('socket reset');
          })(),
        }),
      },
    }),
  );
  note('R03', 'returned result');
} catch (e) {
  note('R03', { escapedException: e.message });
}

const aborted = new AbortController();
aborted.abort();
calls.length = 0;
await invokeRoute({ ...inputs({ [a]: provider(a, [finish]) }), signal: aborted.signal });
note('R04', { callsDespitePreAbort: [...calls] });

const qualityCandidate = structuredClone(profile);
const verdicts = filterEligible({
  request,
  candidates: [qualityCandidate],
  policy,
  tokenNeeds: { inputTokens: 1, toolSchemaTokens: 0, requiredOutputTokens: 1 },
  measurements: {
    [profile.candidateId]: { qualityLowerBound: '0.01', successRate: '0.99', p99Ms: 1 },
  },
  nowMs: Date.parse('2026-09-22T00:00:00Z'),
});
const ranked = rankCandidates({
  verdicts,
  costs: { [profile.candidateId]: { qualityLowerBound: '0.01', expectedCost: money('0.01') } },
  retentionHolds: false,
  compound: false,
  minSavingsToSwitch: money('0.1'),
});
note('R05', { verdicts, ranking: ranked.ok ? ranked.primary : ranked.error });

const retained = rankCandidates({
  verdicts: [a, b].map((candidateId) => ({ candidateId, eligible: true, rejections: [] })),
  costs: {
    [a]: { qualityLowerBound: '0.9', expectedCost: money('10') },
    [b]: { qualityLowerBound: '0.9', expectedCost: money('1') },
  },
  retainedCandidate: a,
  retentionHolds: true,
  compound: false,
  minSavingsToSwitch: money('0.1'),
});
note('R06', { retainedCandidate: a, selected: retained.primary });

const narrowed = resolvePolicy({
  platform: { ...policy, latency: { maxP99Ms: 30000, maxTimeToFirstTokenMs: 100 } },
  platformVersion: 'pol_platform01',
  tenant: { version: 'pol_tenant0001', override: { latency: { maxP99Ms: 20000 } } },
  authenticatedTenant: 'ten_review0001',
});
note('R07', narrowed.ok ? narrowed.effective.rule.latency : narrowed.error);

const tool = (id) => ({
  id,
  version: '1',
  description: 'test',
  inputSchema: { type: 'object' },
  sideEffect: 'read',
  essential: false,
});
const t1 = tool('tool_a'),
  t2 = tool('tool_b');
const bundle = selectTools({
  catalog: [
    { ...t1, bundle: 'pair' },
    { ...t2, bundle: 'pair' },
  ],
  enabled: true,
  relevance: { tool_a: 1, tool_b: 1 },
  relevanceThreshold: 0.5,
  tokenBudget: 100,
  estimateTokens: () => 1,
});
note(
  'R08',
  bundle.ok ? { selectedIds: bundle.selectedIds, omitted: bundle.omitted } : bundle.error,
);
const partialBundle = selectTools({
  catalog: [
    { ...t1, bundle: 'pair' },
    { ...t2, bundle: 'pair' },
  ],
  enabled: true,
  relevance: { tool_a: 1 },
  relevanceThreshold: 0.5,
  tokenBudget: 1,
  estimateTokens: () => 1,
});
note(
  'R08-partial',
  partialBundle.ok
    ? { selectedIds: partialBundle.selectedIds, omitted: partialBundle.omitted }
    : partialBundle.error,
);
const essentials = selectTools({
  catalog: Array.from({ length: 201 }, (_, i) => ({ ...tool(`tool_${i}`), essential: true })),
  enabled: true,
  relevance: {},
  relevanceThreshold: 0.5,
  tokenBudget: 1000,
  estimateTokens: () => 1,
});
note(
  'R09',
  essentials.ok
    ? { selected: essentials.selected.length, omitted: essentials.omitted }
    : essentials.error,
);

const cache = new BoundedCache({ maxEntries: 1, maxBytes: 10 });
cache.set('oversized', 'x'.repeat(100), 1000);
note('R10', cache.snapshot());

const featureCache = createFeatureCache({ maxEntries: 5, maxBytes: 100000, ttlMs: 1000 });
let judgeCalls = 0;
const judge = async (_, questions) => {
  judgeCalls++;
  return {
    ok: true,
    result: {
      answers: Object.fromEntries(
        questions.map((q) => [
          q.name,
          q.kind === 'noul'
            ? { question: q.name, probability: q.name === 'continuity' ? 0.49 : 0.9 }
            : { question: q.name, distribution: [{ option: q.options[0], probability: 1 }] },
        ]),
      ),
    },
  };
};
const understood = await understand({
  request,
  tenantId: 'ten_review0001',
  policy,
  classifierEndpoints: { regions: [], providers: [] },
  estimateTokens: () => 10,
  cache: featureCache,
  judge,
  signal: new AbortController().signal,
  deadlineAtMs: Date.now() + 1000,
  now: Date.now,
});
note('R11-R12', {
  judgeCallsWithEmptyEndpointMetadata: judgeCalls,
  continues: understood.continues,
  uncertain: understood.uncertain,
});

const updated = structuredClone(profile);
updated.revision = 'rev_changed0001';
updated.prices.input.perMillionUnits = '999';
updated.prices.effectiveAt = '2026-09-23T00:00:00Z';
const pub = await publishStagedCatalog(
  { getActiveSnapshot: async () => ({ records: [profile] }), activateSnapshot: async () => {} },
  [updated],
  { allowFixture: true, snapshotId: 'rev_snapshot001', createdAt: '2026-09-23T00:00:00Z' },
);
note('R13', pub);

const duplicatedTerminal = await invokeRoute(
  inputs({ [a]: provider(a, [finish, finish, event('text', { delta: 'after finish' })]) }),
);
note('R14', {
  status: duplicatedTerminal.status,
  eventKinds: duplicatedTerminal.events?.map((e) => e.kind),
});

const budgetCalls = [];
const cheapProvider = {
  id: b,
  invoke: async () => {
    budgetCalls.push(b);
    return {
      actual: { provider: b, model: b },
      events: (async function* () {
        yield finish;
      })(),
    };
  },
};
const budgetResult = await invokeRoute({
  ...inputs({ [a]: provider(a, [finish]), [b]: cheapProvider }),
  attemptCostBound: (id) => money(id === a ? '11' : '1'),
});
note('R15', {
  status: budgetResult.status,
  code: budgetResult.error?.code,
  cheapFallbackCalls: budgetCalls,
});

const unequalCurrencies = rankCandidates({
  verdicts: [a, b].map((candidateId) => ({ candidateId, eligible: true, rejections: [] })),
  costs: {
    [a]: { qualityLowerBound: '0.9', expectedCost: { currency: 'EUR', amount: '1' } },
    [b]: { qualityLowerBound: '0.9', expectedCost: money('2') },
  },
  retentionHolds: false,
  compound: false,
  minSavingsToSwitch: money('0.1'),
});
note('R16', { selectedWithoutExchangeRate: unequalCurrencies.primary });

let cacheJudgeCalls = 0;
const semanticCache = createFeatureCache({ maxEntries: 5, maxBytes: 100000, ttlMs: 1000 });
const semanticBase = {
  request: { ...request, toolSelection: { enabled: false, catalog: [t1] } },
  tenantId: 'ten_review0001',
  policy,
  classifierEndpoints: { regions: ['allowed'], providers: ['allowed'] },
  estimateTokens: () => 10,
  cache: semanticCache,
  judge: async (...args) => {
    cacheJudgeCalls++;
    return judge(...args);
  },
  signal: new AbortController().signal,
  deadlineAtMs: Date.now() + 1000,
  now: Date.now,
};
await understand(semanticBase);
const enabledResult = await understand({
  ...semanticBase,
  request: { ...semanticBase.request, toolSelection: { enabled: true, catalog: [t1] } },
});
note('R17', {
  callsAcrossDisabledThenEnabled: cacheJudgeCalls,
  enabledRequestFromCache: enabledResult.fromCache,
});
const output = JSON.stringify(out, null, 2);
fs.writeFileSync(new URL('./review-traces.json', import.meta.url), output + '\n');
console.log(output);
