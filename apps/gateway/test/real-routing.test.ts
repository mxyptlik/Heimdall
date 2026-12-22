// Real-model routing (CAT-02/06/07, 2026-12-20). DB-free: real OpenRouter metadata
// for the 9 shortlist models (captured fixture), the real shortlist manifest and its
// labelled priors, the real evidence resolver, and prepareRoute with stub stores.
// Proves the vision's core rule end to end: easy work goes to a cheap model, harder
// work to a stronger one, risky work to baseline quality — and every route says the
// numbers were starting estimates, not measurements.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import type { CandidateProfile, PolicyRule, RouteRequest, TenantId } from '@heimdall/contracts';
import {
  candidateIdFor,
  mapOpenRouterToProfile,
  OPENROUTER_PROVIDER,
  OPENROUTER_REGION,
  type OpenRouterModel,
  type SnapshotPayload,
} from '../src/modules/catalog/public.js';
import {
  createEvidenceResolver,
  prepareRoute,
  validateShortlistManifest,
  type RouteServiceDeps,
  type ShortlistManifest,
} from '../src/modules/routing/public.js';
import {
  createFeatureCache,
  type FeatureBundle,
  type JudgeFn,
} from '../src/modules/understanding/public.js';
import { providersByCandidate } from '../src/http/server.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..', '..', '..');
const OBSERVED = '2026-12-20T00:00:00Z';
const NOW = Date.parse('2026-12-20T12:00:00Z');

const manifest = JSON.parse(
  readFileSync(join(ROOT, 'data', 'catalog', 'shortlist.v1.json'), 'utf8'),
) as ShortlistManifest;
const openRouter = (
  JSON.parse(
    readFileSync(join(HERE, 'fixtures', 'openrouter-shortlist-2026-12-20.json'), 'utf8'),
  ) as { data: OpenRouterModel[] }
).data;

function profiles(): CandidateProfile[] {
  return openRouter.map((model) => {
    const profile = mapOpenRouterToProfile(model, OBSERVED);
    if (!profile) throw new Error(`fixture model ${model.id} failed to map`);
    return profile;
  });
}

const id = (openRouterId: string) => candidateIdFor(openRouterId);

function policy(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: id('anthropic/claude-opus-5.5'), maxRegression: '0.08' },
    latency: { maxP99Ms: 300000 },
    reliability: { minSuccessRate: '0.95' },
    riskMinimum: 'standard',
    egress: { regions: [OPENROUTER_REGION], providers: [OPENROUTER_PROVIDER] },
    classifierEgress: { regions: ['jev-region'], providers: ['jev'] },
    budgets: { hardCap: { currency: 'USD', amount: '25.00' } },
  } as PolicyRule;
}

type Answer = { probability: number } | { distribution: { option: string; probability: number }[] };

function judgeFor(intent: string, riskProbability: number): JudgeFn {
  const answers: Record<string, Answer> = {
    continuity: { probability: 0.1 },
    intent: { distribution: [{ option: intent, probability: 1 }] },
    riskEscalation: { probability: riskProbability },
    toolNeed: { probability: 0.1 },
    searchNeed: { probability: 0.1 },
    retrievalNeed: { probability: 0.1 },
    generationNeed: { probability: 0.9 },
    outputCategory: { distribution: [{ option: 'code', probability: 1 }] },
  };
  return (async (_state, questions) => {
    const mapped: Record<string, unknown> = {};
    for (const question of questions) {
      const answer = answers[question.name];
      if (!answer) {
        return {
          ok: false,
          error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'x', retryable: true },
        } as const;
      }
      mapped[question.name] = { question: question.name, ...answer };
    }
    return {
      ok: true,
      result: { answers: mapped, model: 'jev-test', usage: { inputTokens: 10, outputTokens: 2 } },
    };
  }) as JudgeFn;
}

const unavailableJudge: JudgeFn = (async () => ({
  ok: false,
  error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'judge unavailable', retryable: false },
})) as JudgeFn;

function deps(judge: JudgeFn, records = profiles()): RouteServiceDeps {
  const snapshot: SnapshotPayload = {
    revision: 'rev_realsnapshot01',
    records,
    createdAt: OBSERVED,
  } as SnapshotPayload;
  const resolve = createEvidenceResolver({ manifest });
  return {
    stores: {
      verifyApiKey: async () => ({ ok: true, value: { tenantId: 'ten_pilot0000001' as TenantId } }),
      getPolicy: async () => policy(),
      latestPolicyVersion: async () => 'pol_platform0002' as never,
      getActiveSnapshot: async () => snapshot,
    },
    cache: createFeatureCache<FeatureBundle>({ maxEntries: 10, maxBytes: 1 << 20, ttlMs: 1 }),
    judge,
    judgeVersion: 'jev:test',
    classifierEndpoints: { regions: ['jev-region'], providers: ['jev'] },
    estimateTokens: (text: string) => Math.ceil(text.length / 4),
    estimateToolTokens: (def) => JSON.stringify(def).length,
    resolveCandidateInputs: (record, context) => resolve(record, context),
    now: () => NOW,
    allowFixture: false,
  };
}

function request(text: string): RouteRequest {
  return {
    applicationProfile: 'chat',
    policyRef: 'pol_pilot0000001',
    messages: [{ role: 'user', content: [{ type: 'text', text }] }],
  } as RouteRequest;
}

async function route(judge: JudgeFn, text = 'help me with this code') {
  const result = await prepareRoute({ request: request(text), apiKey: 'k' }, deps(judge));
  if (!result.ok) throw new Error(`route failed: ${result.error.code} ${result.error.message}`);
  return result.route;
}

describe('provider dispatch keying', () => {
  it('maps each real candidate to the provider named by its family', () => {
    const openrouter = { name: 'openrouter-adapter' } as never;
    const records = profiles();
    const mapped = providersByCandidate({ openrouter }, records);
    for (const record of records) expect(mapped[record.candidateId]).toBe(openrouter);
  });

  it('prefers a provider injected for the exact candidate', () => {
    const records = profiles();
    const first = records[0] as CandidateProfile;
    const specific = { name: 'specific' } as never;
    const mapped = providersByCandidate(
      { openrouter: { name: 'generic' } as never, [first.candidateId]: specific },
      records,
    );
    expect(mapped[first.candidateId]).toBe(specific);
  });

  it('leaves candidates without a wired provider unmapped', () => {
    expect(Object.keys(providersByCandidate({}, profiles()))).toEqual([]);
  });
});

describe('shortlist manifest', () => {
  it('is valid and names a baseline inside the shortlist', () => {
    expect(validateShortlistManifest(manifest)).toEqual([]);
    expect(manifest.models).toHaveLength(9);
  });

  it('rejects malformed priors and unknown tiers', () => {
    const broken = structuredClone(manifest) as unknown as {
      tierPriors: Record<string, { quality: Record<string, string> }>;
      models: { openRouterId: string; tier: string }[];
    };
    (broken.tierPriors['cheap'] as { quality: Record<string, string> }).quality['default'] = '1.5';
    broken.models.push({ openRouterId: 'x/y', tier: 'nonexistent' });
    const errors = validateShortlistManifest(broken);
    expect(errors.some((e) => e.includes('quality.default'))).toBe(true);
    expect(errors.some((e) => e.includes('unknown tier'))).toBe(true);
  });
});

describe('evidence resolver', () => {
  const resolve = createEvidenceResolver({ manifest });
  const tokenNeeds = { inputTokens: 1000, toolSchemaTokens: 0, requiredOutputTokens: 2000 };
  const byModel = new Map(profiles().map((p) => [p.model.model, p]));

  it('uses intent-specific priors and labels them as priors', () => {
    const haiku = byModel.get('anthropic/claude-haiku-5.5') as CandidateProfile;
    const docs = resolve(haiku, { intent: 'documentation', tokenNeeds });
    const fix = resolve(haiku, { intent: 'bug-fix', tokenNeeds });
    expect(docs?.provenance).toBe('prior');
    expect(docs?.measurements.qualityLowerBound).toBe('0.86');
    expect(fix?.measurements.qualityLowerBound).toBe('0.70');
    // An intent the tier does not list falls back to its default.
    expect(
      resolve(haiku, { intent: 'unheard-of', tokenNeeds })?.measurements.qualityLowerBound,
    ).toBe('0.70');
  });

  it('computes expected cost from the real price schedule', () => {
    const opus = byModel.get('anthropic/claude-opus-5.5') as CandidateProfile;
    // 1000 input x $4/M + 2000 output x $20/M = 0.004 + 0.04 = 0.044
    const resolved = resolve(opus, { intent: 'bug-fix', tokenNeeds });
    expect(resolved?.costs.expectedCost?.currency).toBe('USD');
    expect(Number(resolved?.costs.expectedCost?.amount)).toBeCloseTo(0.044, 9);
  });

  it('lets measured evidence replace priors field by field', () => {
    const measuredResolve = createEvidenceResolver({
      manifest,
      measured: (modelId, intent) =>
        modelId === 'anthropic/claude-haiku-5.5' && intent === 'bug-fix'
          ? { qualityLowerBound: '0.81', sampleCount: 40 }
          : undefined,
    });
    const haiku = byModel.get('anthropic/claude-haiku-5.5') as CandidateProfile;
    const resolved = measuredResolve(haiku, { intent: 'bug-fix', tokenNeeds });
    expect(resolved?.measurements.qualityLowerBound).toBe('0.81');
    expect(resolved?.measurements.p99Ms).toBe(90000); // still the prior
    expect(resolved?.provenance).toBe('mixed');
  });

  it('ignores "measurements" with no samples behind them', () => {
    const empty = createEvidenceResolver({
      manifest,
      measured: () => ({ qualityLowerBound: '0.99', sampleCount: 0 }),
    });
    const haiku = byModel.get('anthropic/claude-haiku-5.5') as CandidateProfile;
    expect(empty(haiku, { intent: 'bug-fix', tokenNeeds })?.measurements.qualityLowerBound).toBe(
      '0.70',
    );
  });

  it('leaves models outside the shortlist unresolved and fixtures without fixture inputs', () => {
    const outsider = { ...(byModel.get('anthropic/claude-haiku-5.5') as CandidateProfile) };
    const renamed = { ...outsider, model: { model: 'someone/else', unresolvedAlias: true } };
    expect(resolve(renamed as CandidateProfile, { intent: 'bug-fix', tokenNeeds })).toBeUndefined();
    expect(
      resolve({ ...outsider, fixture: true }, { intent: 'bug-fix', tokenNeeds }),
    ).toBeUndefined();
  });
});

describe('real-model routing by intent and risk', () => {
  it('sends low-difficulty documentation work to the cheapest model that clears the floor', async () => {
    const result = await route(judgeFor('documentation', 0.05), 'document this function');
    expect(result.candidateId).toBe(id('qwen/qwen4-35b-a3b'));
    expect(result.reasonCodes).toContain('quality_floor_applied');
    expect(result.reasonCodes).toContain('evidence_prior');
    expect(result.reasonCodes).not.toContain('risk_floor');
  });

  it('sends bug fixes past cheap and open-weight models to the cheapest mid model', async () => {
    const result = await route(judgeFor('bug-fix', 0.05), 'fix the race in the scheduler');
    expect(result.candidateId).toBe(id('google/gemini-3.8-flash'));
    // Fallbacks never drop below the floor: no cheap or open-weight model appears.
    for (const fallback of result.rankedFallbacks) {
      expect([
        id('anthropic/claude-sonnet-5.5'),
        id('anthropic/claude-opus-5.5'),
        id('openai/gpt-6.1-sol'),
      ]).toContain(fallback);
    }
  });

  it('holds escalated-risk work to baseline quality', async () => {
    const result = await route(judgeFor('bug-fix', 0.97), 'patch the payment refund logic');
    expect(result.reasonCodes).toContain('risk_floor');
    expect([id('openai/gpt-6.1-sol'), id('anthropic/claude-opus-5.5')]).toContain(
      result.candidateId,
    );
    // gpt-6.1-sol meets the same baseline at half Opus's price.
    expect(result.candidateId).toBe(id('openai/gpt-6.1-sol'));
  });

  it('still routes when Jev is unavailable, conservatively and visibly', async () => {
    const result = await route(unavailableJudge);
    expect(result.reasonCodes).toContain('classifier_degraded');
    expect(result.reasonCodes).toContain('evidence_prior');
    // Unknown intent is "other": mid tier clears the floor, cheap does not.
    expect(result.candidateId).toBe(id('google/gemini-3.8-flash'));
  });

  it('reports a real estimated cost for the chosen model', async () => {
    const result = await route(judgeFor('documentation', 0.05));
    expect(result.estimatedCost?.currency).toBe('USD');
    expect(Number(result.estimatedCost?.amount)).toBeGreaterThan(0);
    expect(Number(result.estimatedCost?.amount)).toBeLessThan(0.01);
  });
});
