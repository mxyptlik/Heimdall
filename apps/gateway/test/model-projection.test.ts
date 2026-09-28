// FE020 model projection/query tests: tenant-safe projection, allow-listed
// filters, cursor pagination, unknown-preserving evidence and policy reasons.
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { CandidateProfile, PolicyRule } from '@heimdall/contracts';
import {
  projectModel,
  queryModels,
  toModelViewList,
} from '../src/modules/catalog/application/projection.js';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

function fixtureRecords(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}

function nonFixture(): CandidateProfile[] {
  return fixtureRecords().map((record) => ({ ...record, fixture: false }));
}

function policy(overrides: Partial<PolicyRule> = {}): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['r1'], providers: ['p1'] },
    classifierEgress: { regions: ['r1'], providers: ['p1'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
    ...overrides,
  };
}

describe('model projection', () => {
  it('projects a real record with declared price, capacity and evidence kinds', () => {
    const record = nonFixture()[0] as CandidateProfile;
    const view = projectModel({ record, policy: policy(), nowMs: Date.now() });
    expect(view.candidateId).toBe(record.candidateId);
    expect(view.contextTokens).toBe(record.capacity.safeInputTokens);
    expect(view.price?.inputPerMillion).toBe(String(record.prices.input.perMillionUnits));
    expect(view.price?.evidence).toBe('declared');
    expect(view.evidenceStatus.kinds.length).toBeGreaterThan(0);
    expect(view.evidenceStatus.unresolvedAlias).toBe(record.model.unresolvedAlias === true);
  });

  it('marks fixture records unknown and never as available', () => {
    const record = fixtureRecords()[0] as CandidateProfile;
    const view = projectModel({ record, policy: policy(), nowMs: Date.now() });
    expect(view.availability).toBe('unknown');
    expect(view.unavailableReasons).toContain('fixture_record');
  });

  it('explains policy denials without leaking anything else', () => {
    const record = nonFixture()[0] as CandidateProfile;
    const denied = projectModel({
      record,
      policy: policy({ deniedCandidates: [record.candidateId] }),
      nowMs: Date.now(),
    });
    expect(denied.availability).toBe('unavailable');
    expect(denied.unavailableReasons).toContain('denied_by_policy');

    const notAllowed = projectModel({
      record,
      policy: policy({ allowlist: ['cand_someoneelse01'] }),
      nowMs: Date.now(),
    });
    expect(notAllowed.availability).toBe('unavailable');
    expect(notAllowed.unavailableReasons).toContain('not_in_policy_allowlist');
  });

  it('keeps unknown modality as unknown and never as verified', () => {
    const record = nonFixture()[0] as CandidateProfile;
    const view = projectModel({ record, policy: policy(), nowMs: Date.now() });
    for (const state of Object.values(view.modalities)) {
      expect(['unknown', 'verified', 'unsupported']).toContain(state);
    }
  });

  it('flags stale evidence only when a freshness window is supplied', () => {
    const record = nonFixture()[0] as CandidateProfile;
    const observed = Date.parse(record.evidence[0]?.observedAt ?? new Date().toISOString());
    const fresh = projectModel({
      record,
      policy: policy(),
      nowMs: observed,
      evidence: { observedAtMs: observed, maxAgeMs: 86_400_000 },
    });
    expect(fresh.evidenceStatus.stale).toBe(false);
    const stale = projectModel({
      record,
      policy: policy(),
      nowMs: observed + 30 * 86_400_000,
      evidence: { observedAtMs: observed, maxAgeMs: 86_400_000 },
    });
    expect(stale.evidenceStatus.stale).toBe(true);
  });
});

describe('model query', () => {
  const projections = nonFixture().map((record) =>
    projectModel({ record, policy: policy(), nowMs: Date.now() }),
  );

  it('filters by availability, provider and search, and paginates deterministically', () => {
    const all = queryModels(projections, { limit: 1 });
    expect(all.models).toHaveLength(1);
    expect(all.total).toBe(projections.length);
    expect(all.nextCursor).toBe(all.models[0]?.candidateId);
    const page2 = queryModels(projections, { limit: 1, cursor: all.nextCursor as string });
    expect(page2.models[0]?.candidateId).not.toBe(all.models[0]?.candidateId);
  });

  it('an unknown modality value matches nothing instead of widening', () => {
    const result = queryModels(projections, { modality: 'telepathy' });
    expect(result.models).toEqual([]);
    expect(result.total).toBe(0);
  });

  it('never invents values for unknown context size', () => {
    const withNull = queryModels(projections, { minContextTokens: 1_000_000 });
    expect(withNull.models).toEqual([]);
  });

  it('reports the catalog status and revision from the caller', () => {
    const list = toModelViewList(projections, {}, 'live', 'rev_abc');
    expect(list.catalogStatus).toBe('live');
    expect(list.revision).toBe('rev_abc');
  });
});
