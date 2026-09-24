// Task-cost estimator tests (T044). Hand-computed fit statistics over the
// committed fixture, leakage refusals, exact unit/double-counting checks,
// fallback rules, evaluation verdicts, and byte-pinned regeneration.
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import {
  estimateTaskCost,
  evaluateEstimator,
  fitEstimator,
  loadTraceDataset,
  observationsFromReport,
  renderEstimatorJson,
  renderEvaluationJson,
  splitTraceDataset,
  validateEstimatorConfig,
  validateEstimatorParams,
  validateTraceDataset,
  type EstimatorParams,
  type TaskTraceDataset,
} from '../src/task-estimator.js';

const ESTIMATOR_DIR = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evaluation',
  'estimator',
);

const PARAMS: EstimatorParams = {
  minGroupSamples: 4,
  minFamilySamples: 4,
  admissionQuantile: '0.9',
  maxUnderPredictionRate: '0.25',
  minMaeImprovementRatio: '0.1',
};

function loadFixture(): { dataset: TaskTraceDataset; sha256: string } {
  const raw = JSON.parse(
    readFileSync(join(ESTIMATOR_DIR, 'estimator-config.json'), 'utf8'),
  ) as unknown;
  const config = validateEstimatorConfig(raw, 'config');
  if (!config.ok) throw new Error('fixture config invalid');
  const loaded = loadTraceDataset(config.value, ESTIMATOR_DIR);
  if (!loaded.ok) throw new Error('fixture dataset invalid');
  return { dataset: loaded.value, sha256: loaded.sha256 };
}

function fitFixture() {
  const { dataset, sha256 } = loadFixture();
  const split = splitTraceDataset(dataset);
  const artifact = fitEstimator({
    estimatorId: 'task-cost-fixture-2026-09-24',
    dataset: split.fit,
    params: PARAMS,
    datasetSha256: sha256,
    generatedAt: '2026-09-24T00:00:00.000Z',
  });
  return { artifact, split, sha256 };
}

describe('estimator fit statistics', () => {
  it('computes hand-verified group statistics from the fixture', () => {
    const { artifact } = fitFixture();
    // bug-fix strong: totals [0.10, 0.10, 0.10, 0.20, 0.20]; 4/5 successes.
    const strong = artifact.families['bug-fix']?.candidates['cand_eval00000001'];
    expect(strong).toMatchObject({
      samples: 5,
      successes: 4,
      successRate: '0.8000',
      successRateLowerBound: '0.4353',
      expectedAttempts: '1.20',
      expectedCost: { USD: '0.14' },
      admissionBound: { USD: '0.2' },
      costPerSuccess: { USD: '0.175' },
      switchLoss: { USD: '0.1' },
      switchLossSamples: 2,
      unknownSpendSamples: 0,
      source: 'fitted',
    });
    // bug-fix cheap: totals [0.04, 0.05, 0.04, 0.04, 0.04]; bound is the p90.
    const cheap = artifact.families['bug-fix']?.candidates['cand_eval00000002'];
    expect(cheap).toMatchObject({
      expectedCost: { USD: '0.042' },
      admissionBound: { USD: '0.05' },
      costPerSuccess: { USD: '0.0525' },
      source: 'fitted',
    });
    // test-writing strong carries a caller-reported verification cost once.
    const verified = artifact.families['test-writing']?.candidates['cand_eval00000001'];
    expect(verified).toMatchObject({
      expectedCost: { USD: '0.09' },
      admissionBound: { USD: '0.12' },
      costPerSuccess: { USD: '0.12' },
    });
  });

  it('pools thin candidates with a conservative family-wide bound', () => {
    const { artifact } = fitFixture();
    const pooled = artifact.families['documentation']?.candidates['cand_eval00000001'];
    expect(pooled).toMatchObject({
      samples: 2,
      source: 'family-pooled',
      expectedCost: { USD: '0.062' },
      // Own rows max at 0.062; the pool also covers the cheaper candidate.
      admissionBound: { USD: '0.062' },
      note: 'family-pooled: own rows 2, family pool 4',
    });
    // Classifier overhead is a per-task mean over rows that measured it.
    expect(artifact.classifierOverhead).toEqual({ USD: '0.002' });
  });

  it('keeps unsupported families baseline-only with a recorded reason', () => {
    const { artifact } = fitFixture();
    const refactor = artifact.families['refactor'];
    expect(refactor?.candidates).toEqual({});
    expect(refactor?.baselineOnlyCandidates['cand_eval00000001']).toContain(
      'below minFamilySamples',
    );
    expect(artifact.fallback.baselineOnlyFamilies).toEqual(['refactor']);
    expect(artifact.status).toBe('fixture-provisional');
  });
});

describe('leakage refusals', () => {
  it('refuses holdout rows when fitting and fit rows when evaluating', () => {
    const { dataset } = loadFixture();
    expect(() =>
      fitEstimator({
        estimatorId: 'leak',
        dataset,
        params: PARAMS,
        datasetSha256: 'sha',
        generatedAt: '2026-09-24T00:00:00.000Z',
      }),
    ).toThrow(/refused holdout rows \(target leakage\): bf-a-h1/);
    const { artifact } = fitFixture();
    expect(() =>
      evaluateEstimator({ artifact, dataset, generatedAt: '2026-09-24T00:00:00.000Z' }),
    ).toThrow(/refused fit rows/);
  });
});

describe('units and double counting', () => {
  it('counts attempts, verification, and classifier exactly once', () => {
    const single: TaskTraceDataset = {
      datasetVersion: 'single.v1',
      observationKind: 'fixture',
      provenance: 'single-row arithmetic check',
      observations: [
        {
          taskId: 'one',
          family: 'bug-fix',
          split: 'fit',
          candidateId: 'cand_eval00000001',
          completed: true,
          recoveryRequests: 1,
          attempts: [
            {
              candidateId: 'cand_eval00000001',
              spend: { currency: 'USD', amount: '0.10' },
              errorCode: null,
              retried: false,
            },
            {
              candidateId: 'cand_eval00000001',
              spend: { currency: 'USD', amount: '0.05' },
              errorCode: 'PROVIDER_UNAVAILABLE',
              retried: true,
            },
          ],
          verificationCost: { currency: 'USD', amount: '0.02' },
          classifierCost: { currency: 'USD', amount: '0.01' },
        },
      ],
    };
    const artifact = fitEstimator({
      estimatorId: 'single',
      dataset: single,
      params: { ...PARAMS, minGroupSamples: 1, minFamilySamples: 1 },
      datasetSha256: 'sha',
      generatedAt: '2026-09-24T00:00:00.000Z',
    });
    // 0.10 + 0.05 + 0.02 + 0.01 = 0.18, each component exactly once.
    expect(artifact.families['bug-fix']?.candidates['cand_eval00000001']?.expectedCost).toEqual({
      USD: '0.18',
    });
    expect(artifact.families['bug-fix']?.candidates['cand_eval00000001']?.expectedAttempts).toBe(
      '2.00',
    );
  });

  it('excludes unknown attempt spend from cost but keeps the outcome', () => {
    const unknown: TaskTraceDataset = {
      datasetVersion: 'unknown.v1',
      observationKind: 'fixture',
      provenance: 'unknown-spend check',
      observations: [
        {
          taskId: 'k1',
          family: 'bug-fix',
          split: 'fit',
          candidateId: 'cand_eval00000001',
          completed: false,
          recoveryRequests: 0,
          attempts: [
            {
              candidateId: 'cand_eval00000001',
              spend: { currency: 'USD', amount: '0.10' },
              errorCode: null,
              retried: false,
            },
            {
              candidateId: 'cand_eval00000001',
              spend: null,
              errorCode: 'PROVIDER_UNAVAILABLE',
              retried: true,
            },
          ],
        },
        {
          taskId: 'k2',
          family: 'bug-fix',
          split: 'fit',
          candidateId: 'cand_eval00000001',
          completed: true,
          recoveryRequests: 0,
          attempts: [
            {
              candidateId: 'cand_eval00000001',
              spend: { currency: 'USD', amount: '0.20' },
              errorCode: null,
              retried: false,
            },
          ],
        },
      ],
    };
    const artifact = fitEstimator({
      estimatorId: 'unknown',
      dataset: unknown,
      params: { ...PARAMS, minGroupSamples: 2, minFamilySamples: 2 },
      datasetSha256: 'sha',
      generatedAt: '2026-09-24T00:00:00.000Z',
    });
    const group = artifact.families['bug-fix']?.candidates['cand_eval00000001'];
    expect(group?.unknownSpendSamples).toBe(1);
    // Mean over the one known row only: unknown spend is never treated as zero.
    expect(group?.expectedCost).toEqual({ USD: '0.2' });
    expect(group?.successes).toBe(1);
  });
});

describe('estimateTaskCost', () => {
  it('returns expected cost, admission bound, and measured switch loss separately', () => {
    const { artifact } = fitFixture();
    const direct = estimateTaskCost(artifact, {
      family: 'bug-fix',
      candidateId: 'cand_eval00000001',
    });
    expect(direct).toMatchObject({
      ok: true,
      expectedRemainingCost: { USD: '0.14' },
      admissionUpperBound: { USD: '0.2' },
      costPerSuccess: { USD: '0.175' },
      switchLossApplied: null,
    });
    const switched = estimateTaskCost(artifact, {
      family: 'bug-fix',
      candidateId: 'cand_eval00000001',
      priorCandidate: 'cand_eval00000002',
    });
    expect(switched).toMatchObject({
      ok: true,
      expectedRemainingCost: { USD: '0.24' },
      switchLossApplied: { USD: '0.1' },
    });
    // The prior candidate being the same is not a switch.
    const same = estimateTaskCost(artifact, {
      family: 'bug-fix',
      candidateId: 'cand_eval00000001',
      priorCandidate: 'cand_eval00000001',
    });
    expect(same).toMatchObject({
      ok: true,
      expectedRemainingCost: { USD: '0.14' },
      switchLossApplied: null,
    });
  });

  it('refuses unsupported families and baseline-only candidates', () => {
    const { artifact } = fitFixture();
    const unsupported = estimateTaskCost(artifact, {
      family: 'refactor',
      candidateId: 'cand_eval00000001',
    });
    expect(unsupported.ok).toBe(false);
    if (unsupported.ok) return;
    expect(unsupported.reason).toContain('baseline-only');
    const unknown = estimateTaskCost(artifact, {
      family: 'bug-fix',
      candidateId: 'cand_missing0001',
    });
    expect(unknown.ok).toBe(false);
    if (unknown.ok) return;
    expect(unknown.reason).toContain('no fit observations');
  });
});

describe('evaluation on the holdout split', () => {
  it('matches the hand-computed verdicts and keeps losers baseline-only', () => {
    const { artifact, split } = fitFixture();
    const evaluation = evaluateEstimator({
      artifact,
      dataset: split.holdout,
      generatedAt: '2026-09-24T00:00:00.000Z',
    });
    const verdict = (family: string, candidateId: string) =>
      evaluation.groups.find(
        (group) => group.family === family && group.candidateId === candidateId,
      );
    expect(verdict('bug-fix', 'cand_eval00000001')).toMatchObject({
      verdict: 'beats-baseline',
      maeFitted: { USD: '0.03' },
      maeConservative: { USD: '0.05' },
      maeImprovementRatio: '0.4000',
      underPredictions: 0,
    });
    expect(verdict('test-writing', 'cand_eval00000001')).toMatchObject({
      verdict: 'beats-baseline',
      maeImprovementRatio: '0.8571',
    });
    const lossy = verdict('test-writing', 'cand_eval00000002');
    expect(lossy?.verdict).toBe('does-not-beat');
    expect(lossy?.underPredictionRate).toBe('1.0000');
    expect(lossy?.reasons.join(' ')).toContain('under-prediction');
    const pooled = verdict('documentation', 'cand_eval00000001');
    expect(pooled?.verdict).toBe('does-not-beat');
    expect(pooled?.reasons.join(' ')).toContain('MAE improvement');
    expect(evaluation.baselineOnlyRows).toEqual(['ref-a-h1']);
    expect(evaluation.overall).toMatchObject({ beats: 3, doesNotBeat: 2, insufficient: 0 });
  });
});

describe('report conversion', () => {
  it('maps evaluation reports to observations without inventing costs', () => {
    const converted = observationsFromReport({
      report: {
        runId: 'run-1',
        mode: 'replay',
        results: [
          {
            taskId: 't1',
            status: 'completed',
            attempts: [
              {
                candidateId: 'cand_eval00000001',
                spend: { currency: 'USD', amount: '0.10' },
                retried: false,
              },
              {
                candidateId: 'cand_eval00000001',
                error: { code: 'PROVIDER_UNAVAILABLE' },
                retried: true,
              },
            ],
          },
          {
            taskId: 't2',
            status: 'failed',
            attempts: [{ candidateId: 'cand_eval00000001', retried: false }],
          },
        ],
      },
      tasks: [
        { id: 't1', family: 'bug-fix' },
        { id: 't2', family: 'test-writing' },
      ],
      splitOf: (taskId) => (taskId === 't1' ? 'fit' : 'holdout'),
    });
    expect(converted.observationKind).toBe('fixture');
    expect(converted.observations).toHaveLength(2);
    expect(converted.observations[0]).toMatchObject({
      taskId: 't1',
      family: 'bug-fix',
      split: 'fit',
      completed: true,
      recoveryRequests: 1,
    });
    expect(converted.observations[0]?.attempts[1]).toMatchObject({
      spend: null,
      errorCode: 'PROVIDER_UNAVAILABLE',
      retried: true,
    });
    expect(converted.observations[1]).toMatchObject({
      taskId: 't2',
      split: 'holdout',
      completed: false,
    });
  });
});

describe('validation', () => {
  it('rejects malformed datasets and parameters', () => {
    const badSplit = validateTraceDataset(
      {
        datasetVersion: 'x',
        observationKind: 'fixture',
        provenance: 'p',
        observations: [
          {
            taskId: 'a',
            family: 'f',
            split: 'sometimes',
            candidateId: 'c',
            completed: true,
            recoveryRequests: 0,
            attempts: [{ candidateId: 'c', spend: null, errorCode: null, retried: false }],
          },
        ],
      },
      'fixture',
    );
    expect(badSplit.ok).toBe(false);
    const dup = validateTraceDataset(
      {
        datasetVersion: 'x',
        observationKind: 'fixture',
        provenance: 'p',
        observations: [
          {
            taskId: 'a',
            family: 'f',
            split: 'fit',
            candidateId: 'c',
            completed: true,
            recoveryRequests: 0,
            attempts: [{ candidateId: 'c', spend: null, errorCode: null, retried: false }],
          },
          {
            taskId: 'a',
            family: 'f',
            split: 'fit',
            candidateId: 'c',
            completed: true,
            recoveryRequests: 0,
            attempts: [{ candidateId: 'c', spend: null, errorCode: null, retried: false }],
          },
        ],
      },
      'fixture',
    );
    expect(dup.ok).toBe(false);
    const badParams = validateEstimatorParams(
      { minGroupSamples: 0, admissionQuantile: '0.4' },
      'config',
    );
    expect(badParams.ok).toBe(false);
    if (badParams.ok) return;
    const fields = badParams.errors.map((error) => error.field);
    // Supplied fields are rejected; absent required fields are named too.
    expect(fields).toEqual(
      expect.arrayContaining([
        'params.minGroupSamples',
        'params.admissionQuantile',
        'params.minFamilySamples',
        'params.maxUnderPredictionRate',
        'params.minMaeImprovementRatio',
      ]),
    );
  });
});

describe('committed artifact regeneration', () => {
  it('reproduces the committed artifact and evaluation byte-for-byte', () => {
    const { artifact, split } = fitFixture();
    expect(renderEstimatorJson(artifact)).toBe(
      readFileSync(join(ESTIMATOR_DIR, 'task-cost-estimator.json'), 'utf8'),
    );
    const evaluation = evaluateEstimator({
      artifact,
      dataset: split.holdout,
      generatedAt: '2026-09-24T00:00:00.000Z',
    });
    expect(renderEvaluationJson(evaluation)).toBe(
      readFileSync(join(ESTIMATOR_DIR, 'task-cost-evaluation.json'), 'utf8'),
    );
  });
});
