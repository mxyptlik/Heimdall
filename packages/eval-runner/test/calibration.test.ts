// Calibration tests (T042). Hand-computed metrics, proposal rules, staleness
// binding, and byte-identical regeneration of the committed fixture
// artifacts (the drift guard: change the dataset or rules and this fails
// until the artifact is regenerated).
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import {
  calibrate,
  choiceMetrics,
  latencySummary,
  loadCalibrationDataset,
  noulMetrics,
  percentile,
  proposeNoulThreshold,
  renderThresholdsJson,
  validateCalibrationConfig,
  validateCalibrationDataset,
  validateThresholdsArtifact,
  wilsonLowerBound,
  type CalibrationDataset,
  type CalibrationTargets,
  type NoulCalibrationCase,
} from '../src/calibration.js';

const CALIBRATION_DIR = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evaluation',
  'calibration',
);

function baseTargets(overrides: Partial<CalibrationTargets> = {}): CalibrationTargets {
  return {
    minPrecision: '0.85',
    maxAbstention: '0.35',
    confidence: '0.90',
    minAffirmedCases: 5,
    minBandCases: 4,
    ...overrides,
  };
}

function noulCase(id: string, probability: number, gold: boolean): NoulCalibrationCase {
  return {
    id,
    question: 'continuity',
    kind: 'noul',
    language: 'en',
    slice: 'core',
    latencyMs: 50,
    probability,
    gold,
  };
}

describe('wilsonLowerBound', () => {
  it('stays inside known ranges and orders by evidence strength', () => {
    expect(wilsonLowerBound(0, 10, '0.90')).toBe(0);
    const perfect10 = wilsonLowerBound(10, 10, '0.90');
    expect(perfect10).toBeGreaterThan(0.74);
    expect(perfect10).toBeLessThan(0.82);
    const perfect16 = wilsonLowerBound(16, 16, '0.90');
    expect(perfect16).toBeGreaterThan(0.85);
    const mixed = wilsonLowerBound(8, 10, '0.90');
    expect(mixed).toBeGreaterThan(0.49);
    expect(mixed).toBeLessThan(0.6);
    // More evidence at the same rate tightens the bound; more confidence lowers it.
    expect(wilsonLowerBound(20, 20, '0.90')).toBeGreaterThan(perfect10);
    expect(wilsonLowerBound(10, 10, '0.99')).toBeLessThan(perfect10);
  });
});

describe('noulMetrics', () => {
  it('computes exact confusion, precision, recall, Brier, and ECE', () => {
    const cases = [
      noulCase('a', 0.9, true),
      noulCase('b', 0.8, true),
      noulCase('c', 0.7, false),
      noulCase('d', 0.2, false),
    ];
    const metrics = noulMetrics(cases, 0.75, 0, '0.90');
    expect(metrics).toMatchObject({
      cases: 4,
      tp: 2,
      fp: 0,
      tn: 2,
      fn: 0,
      decided: 4,
      abstained: 0,
      precision: '1.0000',
      recall: '1.0000',
      coverage: '1.0000',
      // Brier: (0.01 + 0.04 + 0.49 + 0.04) / 4 = 0.145.
      brier: '0.1450',
      // ECE: |0.2−0|·0.25 + |0.7−0|·0.25 + |0.8−1|·0.25 + |0.9−1|·0.25 = 0.3.
      ece: '0.3000',
    });
    expect(metrics.precisionLowerBound).not.toBeNull();
    // Wilson 95%… 90% lower bound for 2/2 is ~0.42.
    expect(Number(metrics.precisionLowerBound)).toBeGreaterThan(0.4);
    expect(Number(metrics.precisionLowerBound)).toBeLessThan(0.45);
  });

  it('abstains inside the margin and re-scores coverage', () => {
    const cases = [
      noulCase('a', 0.9, true),
      noulCase('b', 0.8, true),
      noulCase('c', 0.7, false),
      noulCase('d', 0.2, false),
    ];
    const metrics = noulMetrics(cases, 0.75, 0.1, '0.90');
    // |0.7| and |0.8| land inside; only 0.9 and 0.2 decide.
    expect(metrics.abstained).toBe(2);
    expect(metrics.decided).toBe(2);
    expect(metrics.coverage).toBe('0.5000');
    expect(metrics.precision).toBe('1.0000');
  });
});

describe('proposeNoulThreshold', () => {
  it('selects the smallest supported threshold and an observed band margin', () => {
    const cases = [
      noulCase('p1', 0.95, true),
      noulCase('p2', 0.9, true),
      noulCase('p3', 0.85, true),
      noulCase('p4', 0.8, true),
      noulCase('p5', 0.75, true),
      noulCase('p6', 0.7, true),
      noulCase('n1', 0.65, false),
      noulCase('n2', 0.6, false),
      noulCase('n3', 0.55, false),
      noulCase('n4', 0.5, false),
      noulCase('n5', 0.2, false),
      noulCase('n6', 0.1, false),
    ];
    const proposal = proposeNoulThreshold(cases, baseTargets({ minPrecision: '0.65' }));
    // Threshold 0.66 is the smallest grid point above the 0.65 noise case;
    // margin 0.09 is the smallest width reaching the 4-case minimum band
    // (0.75 sits exactly 0.09 away and counts as within).
    expect(proposal).toMatchObject({ threshold: 0.66, margin: 0.09, sampleSize: 12, affirmed: 6 });
    expect(proposal.reason).toContain('band ±0.09');
  });

  it('leaves under-powered questions unresolved instead of inventing a number', () => {
    const cases = [
      noulCase('a', 0.95, true),
      noulCase('b', 0.9, true),
      noulCase('c', 0.85, true),
      noulCase('d', 0.2, false),
    ];
    const proposal = proposeNoulThreshold(cases, baseTargets());
    expect(proposal.threshold).toBeNull();
    expect(proposal.margin).toBeNull();
    expect(proposal.reason).toContain('no threshold');
  });

  it('rejects a margin that abstains beyond its bound', () => {
    const cases = [
      noulCase('p1', 0.95, true),
      noulCase('p2', 0.9, true),
      noulCase('p3', 0.85, true),
      noulCase('p4', 0.8, true),
      noulCase('p5', 0.75, true),
      noulCase('p6', 0.7, true),
      noulCase('n1', 0.65, false),
      noulCase('n2', 0.6, false),
      noulCase('n3', 0.55, false),
      noulCase('n4', 0.5, false),
      noulCase('n5', 0.2, false),
      noulCase('n6', 0.1, false),
    ];
    const proposal = proposeNoulThreshold(
      cases,
      baseTargets({ minPrecision: '0.65', maxAbstention: '0.1' }),
    );
    expect(proposal.threshold).toBeNull();
    expect(proposal.reason).toContain('abstains');
  });
});

describe('choiceMetrics', () => {
  it('counts stable top-1 accuracy', () => {
    const cases = [
      {
        id: 'c1',
        question: 'intent',
        kind: 'choice' as const,
        language: 'en',
        slice: 'core',
        latencyMs: 10,
        distribution: [
          { option: 'bug-fix', probability: 0.6 },
          { option: 'refactor', probability: 0.4 },
        ],
        goldOption: 'bug-fix',
      },
      {
        id: 'c2',
        question: 'intent',
        kind: 'choice' as const,
        language: 'de',
        slice: 'core',
        latencyMs: 10,
        distribution: [
          { option: 'bug-fix', probability: 0.5 },
          { option: 'refactor', probability: 0.5 },
        ],
        goldOption: 'refactor',
      },
    ];
    // Ties keep registry order: bug-fix wins the tie and misses.
    expect(choiceMetrics(cases)).toEqual({ cases: 2, correct: 1, accuracy: '0.5000' });
  });
});

describe('latency summaries', () => {
  it('uses nearest-rank percentiles', () => {
    const values = Array.from({ length: 10 }, (_, i) => i + 1);
    expect(percentile(values, 50)).toBe(5);
    expect(percentile(values, 95)).toBe(10);
    expect(percentile(values, 99)).toBe(10);
    expect(latencySummary([])).toEqual({ count: 0, p50Ms: 0, p95Ms: 0, p99Ms: 0 });
    expect(latencySummary([5, 1, 3])).toEqual({ count: 3, p50Ms: 3, p95Ms: 5, p99Ms: 5 });
  });
});

describe('dataset and config validation', () => {
  it('accepts the committed fixture and rejects malformed shapes', () => {
    const raw = JSON.parse(
      readFileSync(join(CALIBRATION_DIR, 'classifier-cases.v1.json'), 'utf8'),
    ) as unknown;
    const loaded = validateCalibrationDataset(raw, 'fixture');
    expect(loaded.ok).toBe(true);

    const base = raw as { cases: Record<string, unknown>[] };
    const mutations: [string, unknown][] = [
      ['unknown observation kind', { ...(raw as object), observationKind: 'maybe' }],
      [
        'gold outside options',
        {
          ...(raw as object),
          cases: [
            {
              ...base.cases[0],
              kind: 'choice',
              distribution: [{ option: 'a', probability: 1 }],
              goldOption: 'b',
            },
          ],
        },
      ],
      [
        'distribution not summing',
        {
          ...(raw as object),
          cases: [
            {
              ...base.cases[0],
              kind: 'choice',
              distribution: [
                { option: 'a', probability: 0.4 },
                { option: 'b', probability: 0.4 },
              ],
              goldOption: 'a',
            },
          ],
        },
      ],
      [
        'probability out of range',
        { ...(raw as object), cases: [{ ...base.cases[0], probability: 1.2 }] },
      ],
      ['missing rubric version', { ...(raw as object), rubricVersions: { continuity: 'v1' } }],
      ['duplicate ids', { ...(raw as object), cases: [base.cases[0], base.cases[0]] }],
    ];
    for (const [label, mutated] of mutations) {
      const result = validateCalibrationDataset(mutated, 'fixture');
      expect(result.ok, label).toBe(false);
    }
  });

  it('validates calibration targets and rejects unknown confidences', () => {
    const config = {
      calibrationId: 'x',
      datasetFile: 'd.json',
      outDir: '.',
      targets: { minPrecision: '0.8', confidence: '0.5' },
    };
    expect(validateCalibrationConfig(config, 'c').ok).toBe(false);
    const okConfig = {
      calibrationId: 'x',
      datasetFile: 'd.json',
      outDir: '.',
      targets: { minPrecision: '0.8' },
      fixedNow: '2026-09-24T00:00:00.000Z',
    };
    const validated = validateCalibrationConfig(okConfig, 'c');
    expect(validated.ok).toBe(true);
    if (!validated.ok) return;
    expect(validated.value.targets).toMatchObject({
      maxAbstention: '0.25',
      confidence: '0.95',
      minAffirmedCases: 5,
      minBandCases: 5,
    });
  });
});

describe('thresholds artifact binding', () => {
  it('goes stale on any model, engine, projector, or rubric change', () => {
    const artifact = {
      artifactVersion: 'classifier-thresholds.v1' as const,
      calibrationId: 'x',
      generatedAt: '2026-09-24T00:00:00.000Z',
      status: 'fixture-provisional' as const,
      observationKind: 'fixture' as const,
      datasetSha256: 'abc',
      binding: {
        engine: 'typesafe-jev',
        model: 'jev-1.13.0',
        projectorVersion: 'v1',
        rubricVersions: { continuity: 'v1', intent: 'v1' },
      },
      targets: baseTargets(),
      noul: { continuity: { threshold: 0.6, margin: 0.1, sampleSize: 20 } },
      unresolved: [],
      notes: 'fixture',
    };
    const current = {
      engine: 'typesafe-jev',
      model: 'jev-1.13.0',
      projectorVersion: 'v1',
      rubricVersions: { continuity: 'v1', intent: 'v1' },
    };
    expect(validateThresholdsArtifact(artifact, current)).toEqual({ ok: true });
    for (const [label, mutated] of [
      ['model', { ...current, model: 'jev-1.14.0' }],
      ['engine', { ...current, engine: 'other' }],
      ['projector', { ...current, projectorVersion: 'v2' }],
      ['rubric version', { ...current, rubricVersions: { continuity: 'v2', intent: 'v1' } }],
      [
        'rubric added',
        { ...current, rubricVersions: { continuity: 'v1', intent: 'v1', toolRelevance: 'v1' } },
      ],
      ['rubric removed', { ...current, rubricVersions: { continuity: 'v1' } }],
    ] as [string, typeof current][]) {
      const result = validateThresholdsArtifact(artifact, mutated);
      expect(result.ok, label).toBe(false);
      if (result.ok) continue;
      expect(result.stale.length, label).toBeGreaterThan(0);
    }
  });
});

describe('committed fixture regeneration', () => {
  it('reproduces the committed thresholds and report byte-for-byte', () => {
    const raw = JSON.parse(
      readFileSync(join(CALIBRATION_DIR, 'calibration-config.json'), 'utf8'),
    ) as unknown;
    const validated = validateCalibrationConfig(raw, 'config');
    expect(validated.ok).toBe(true);
    if (!validated.ok) return;
    const dataset = loadCalibrationDataset(validated.value, CALIBRATION_DIR);
    expect(dataset.ok).toBe(true);
    if (!dataset.ok) return;
    const result = calibrate({
      calibrationId: validated.value.calibrationId,
      dataset: dataset.value,
      targets: validated.value.targets,
      datasetSha256: dataset.sha256,
      generatedAt: validated.value.fixedNow as string,
    });
    expect(renderThresholdsJson(result.thresholds)).toBe(
      readFileSync(join(CALIBRATION_DIR, 'thresholds.json'), 'utf8'),
    );
    expect(renderThresholdsJson(result.thresholds)).toBe(
      renderThresholdsJson(
        JSON.parse(readFileSync(join(CALIBRATION_DIR, 'thresholds.json'), 'utf8')) as never,
      ),
    );
    // Structural expectations of the fixture design: resolved questions get
    // supportive metrics; under-powered ones stay unresolved.
    expect(Object.keys(result.thresholds.noul).sort()).toEqual([
      'continuity',
      'generationNeed',
      'retrievalNeed',
      'toolNeed',
    ]);
    expect(result.thresholds.unresolved.map((entry) => entry.question).sort()).toEqual([
      'riskEscalation',
      'searchNeed',
    ]);
    const continuity = result.report.questions.find((row) => row.question === 'continuity');
    expect(continuity?.proposal?.threshold).toBe(0.61);
    expect(continuity?.proposal?.margin).toBe(0.16);
    expect(Number(continuity?.noul?.precisionLowerBound)).toBeGreaterThanOrEqual(0.85);
    expect(result.report.status).toBe('fixture-provisional');
    expect(result.report.latency.overall.count).toBe(result.report.totals.cases);
  });

  it('is deterministic across repeated calibrations', () => {
    const raw = JSON.parse(
      readFileSync(join(CALIBRATION_DIR, 'classifier-cases.v1.json'), 'utf8'),
    ) as CalibrationDataset;
    const args = {
      calibrationId: 'det-001',
      dataset: raw,
      targets: baseTargets(),
      datasetSha256: 'sha',
      generatedAt: '2026-09-24T00:00:00.000Z',
    };
    expect(renderThresholdsJson(calibrate(args).thresholds)).toBe(
      renderThresholdsJson(calibrate(args).thresholds),
    );
  });
});
