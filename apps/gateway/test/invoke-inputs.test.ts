// FE026 provider wiring and real-input construction tests. Keyless: no provider
// is called; the focus is that the deployed process derives real inputs.
import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { CandidateProfile, PolicyRule, RouteRequest } from '@heimdall/contracts';
import { buildProviders } from '../src/modules/invocation/application/providers.js';
import { attemptCostBound } from '../src/modules/invocation/application/price-bound.js';
import {
  capabilityFromRecord,
  hardCapFor,
  outputSchemaFor,
  rankAttempts,
  toolDefinitionsFor,
} from '../src/modules/invocation/application/invoke-inputs.js';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

function records(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}

const policy: PolicyRule = {
  allowlist: [],
  quality: { reference: 'b', maxRegression: '0.05' },
  latency: { maxP99Ms: 30000 },
  reliability: { minSuccessRate: '0.99' },
  riskMinimum: 'standard',
  egress: { regions: ['r1'], providers: ['p1'] },
  classifierEgress: { regions: ['r1'], providers: ['p1'] },
  budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
};

describe('provider wiring', () => {
  it('wires nothing and stays startable when no key is configured', () => {
    const wiring = buildProviders({});
    expect(wiring.providers).toEqual({});
    expect(wiring.configured).toEqual([]);
  });

  it('wires OpenRouter when a key is present, without exposing the key', () => {
    const wiring = buildProviders({ openrouterApiKey: 'sk-secret-value' });
    expect(Object.keys(wiring.providers)).toEqual(['openrouter']);
    expect(wiring.configured).toEqual(['openrouter']);
    // The registry never contains the secret value itself in a readable field.
    expect(JSON.stringify(wiring.configured)).not.toContain('sk-secret-value');
  });

  it('wires native and compatible providers separately for explicit attribution', () => {
    const wiring = buildProviders({
      openaiApiKey: 'sk-openai',
      compatibleBaseUrl: 'http://127.0.0.1:11434/v1',
      compatibleApiKey: 'local',
    });
    expect(new Set(wiring.configured)).toEqual(new Set(['openai', 'openai-compatible']));
  });

  it('treats a blank key as not configured', () => {
    const wiring = buildProviders({ openrouterApiKey: '   ' });
    expect(wiring.configured).toEqual([]);
  });
});

describe('real coordinator inputs', () => {
  const record = records()[0] as CandidateProfile;

  it('derives capability from the record and keeps unknown modalities unknown', () => {
    const capability = capabilityFromRecord(record);
    expect(capability.candidate).toBe(record.candidateId);
    expect(capability.capacity).toEqual(record.capacity);
    for (const state of Object.values(capability.modalities)) {
      expect(['unknown', 'verified', 'unsupported']).toContain(state);
    }
  });

  it('prices a real admission bound and refuses an unpriced candidate', () => {
    const bound = attemptCostBound(record, {
      inputTokens: 1000,
      toolSchemaTokens: 500,
      outputReserveTokens: 2000,
    });
    expect(bound).toBeDefined();
    expect(bound?.currency).toBe('USD');
    expect(Number(bound?.amount)).toBeGreaterThan(0);

    const unpriced: CandidateProfile = {
      ...record,
      prices: {
        ...record.prices,
        input: { currency: 'USD', perMillionUnits: 'n/a' },
      },
    };
    expect(
      attemptCostBound(unpriced, { inputTokens: 10, toolSchemaTokens: 0, outputReserveTokens: 10 }),
    ).toBeUndefined();
  });

  it('refuses a selected tool with no definition instead of inventing one', () => {
    const request = {
      applicationProfile: 'coding-agent',
      policyRef: 'v1',
      messages: [{ role: 'user', content: [{ type: 'text', text: 'hi' }] }],
      toolSelection: {
        enabled: true,
        catalog: [
          record.tools
            ? {
                id: 'read_file',
                description: 'r',
                inputSchema: {},
                sideEffect: 'read',
                version: 'v1',
                essential: true,
              }
            : {
                id: 'read_file',
                description: 'r',
                inputSchema: {},
                sideEffect: 'read',
                version: 'v1',
                essential: true,
              },
        ],
      },
    } as unknown as RouteRequest;
    const missing = toolDefinitionsFor(request, ['not_in_catalog']);
    expect(missing.ok).toBe(false);
    const found = toolDefinitionsFor(request, ['read_file']);
    expect(found.ok).toBe(true);
    if (found.ok) expect(found.tools[0]?.id).toBe('read_file');
  });

  it('takes the hard cap from the policy and refuses when absent', () => {
    expect(hardCapFor(policy)?.amount).toBe('100.00');
    const noCap = { ...policy, budgets: {} } as PolicyRule;
    expect(hardCapFor(noCap)).toBeUndefined();
  });

  it('orders ranked attempts primary-first with real fallbacks', () => {
    const all = records();
    const primary = all[0] as CandidateProfile;
    const fallback = all[1] as CandidateProfile;
    const ranked = rankAttempts({
      record: primary,
      policy,
      request: {} as RouteRequest,
      selectedToolIds: [],
      fallbackCandidateIds: [fallback.candidateId],
      recordsById: new Map(all.map((r) => [r.candidateId, r])),
      ledger: {
        hardCap: policy.budgets.hardCap,
        reservedActive: { currency: 'USD', amount: '0' },
        confirmedTotal: { currency: 'USD', amount: '0' },
        uncertainTotal: { currency: 'USD', amount: '0' },
      },
      attemptCostBound: () => undefined,
    });
    expect(ranked[0]?.candidateId).toBe(primary.candidateId);
    expect(ranked[1]?.candidateId).toBe(fallback.candidateId);
    expect(ranked[0]?.model).toBe(primary.model.model);
  });

  it('forwards an output schema and omits an empty one', () => {
    expect(outputSchemaFor({} as RouteRequest)).toBeUndefined();
    const withSchema = { outputSchema: { type: 'object' } } as unknown as RouteRequest;
    expect(outputSchemaFor(withSchema)).toEqual({ type: 'object' });
  });
});

void vi;
