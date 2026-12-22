// Calibration binding drift check (T042). The committed thresholds artifact
// must match the current engine pin, projector version, and every rubric
// version. Bumping any of them invalidates the calibration: this test fails
// until the fixture is regenerated (and, for production, until a live
// recalibration runs). Also proves the artifact's per-question thresholds
// and margins are directly usable as ClassifierThresholds by the service.
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import type { PolicyRule, RouteRequest } from '@heimdall/contracts';
import {
  createFeatureCache,
  ENGINE_SPEC,
  PROJECTOR_SPEC,
  RUBRICS,
  understand,
  validateThresholds,
  type ChoiceAnswer,
  type ClassifierThresholds,
  type FeatureBundle,
  type JudgeFn,
  type NoulAnswer,
} from '../src/modules/understanding/public.js';

const ARTIFACT_PATH = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evaluation',
  'calibration',
  'thresholds.json',
);

interface ThresholdsArtifact {
  readonly artifactVersion: string;
  readonly calibrationId: string;
  readonly status: string;
  readonly observationKind: string;
  readonly datasetSha256: string;
  readonly binding: {
    readonly engine: string;
    readonly model: string;
    readonly projectorVersion: string;
    readonly rubricVersions: Record<string, string>;
  };
  readonly noul: Record<string, { threshold: number; margin: number; sampleSize: number }>;
  readonly unresolved: { question: string; reason: string }[];
}

function loadArtifact(): ThresholdsArtifact {
  return JSON.parse(readFileSync(ARTIFACT_PATH, 'utf8')) as ThresholdsArtifact;
}

/** The loader an operator wiring would use: artifact → ClassifierThresholds. */
function thresholdsFromArtifact(artifact: ThresholdsArtifact): ClassifierThresholds {
  return {
    version: `${artifact.calibrationId}:${artifact.datasetSha256.slice(0, 8)}`,
    noulThreshold: 0.5,
    uncertaintyMargin: 0.1,
    perQuestion: Object.fromEntries(
      Object.entries(artifact.noul).map(([question, entry]) => [
        question,
        { threshold: entry.threshold, margin: entry.margin },
      ]),
    ),
  };
}

function policy(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'test-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

function request(): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_test000001',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
  };
}

function judgeWith(continuity: number): JudgeFn {
  return (async (_state, questions) => {
    const answers: Record<string, NoulAnswer | ChoiceAnswer> = {};
    for (const question of questions) {
      if (question.name === 'continuity') {
        answers[question.name] = { question: question.name, probability: continuity };
        continue;
      }
      if (question.kind === 'choice') {
        const options = question.options ?? ['other'];
        answers[question.name] = {
          question: question.name,
          distribution: options.map((option, index) => ({
            option,
            probability: index === 0 ? 0.9 : 0.1 / Math.max(1, options.length - 1),
          })),
        };
        continue;
      }
      answers[question.name] = { question: question.name, probability: 0.1 };
    }
    return {
      ok: true,
      result: { answers, model: 'test-judge-model', usage: { inputTokens: 5, outputTokens: 1 } },
    };
  }) as JudgeFn;
}

describe('committed calibration artifact binding', () => {
  it('matches the pinned engine, projector, and every rubric version', () => {
    const artifact = loadArtifact();
    expect(artifact.artifactVersion).toBe('classifier-thresholds.v1');
    expect(artifact.binding.engine).toBe(ENGINE_SPEC.engine);
    expect(artifact.binding.model).toBe(ENGINE_SPEC.pinnedModel);
    expect(artifact.binding.projectorVersion).toBe(PROJECTOR_SPEC.version);
    const registry = Object.fromEntries(RUBRICS.map((entry) => [entry.name, entry.version]));
    expect(artifact.binding.rubricVersions).toEqual(registry);
  });

  it('stays explicitly provisional: fixture status, never live accuracy', () => {
    const artifact = loadArtifact();
    expect(artifact.status).toBe('fixture-provisional');
    expect(artifact.observationKind).toBe('fixture');
    expect(artifact.unresolved.length).toBeGreaterThan(0);
    expect(Object.keys(artifact.noul).length).toBeGreaterThan(0);
    for (const entry of Object.values(artifact.noul)) {
      expect(entry.threshold).toBeGreaterThanOrEqual(0);
      expect(entry.threshold).toBeLessThanOrEqual(1);
      expect(entry.margin).toBeGreaterThanOrEqual(0);
      expect(entry.sampleSize).toBeGreaterThan(0);
    }
  });

  it('drives the service directly through the thresholds dependency', async () => {
    const artifact = loadArtifact();
    const thresholds = thresholdsFromArtifact(artifact);
    // The loader's output is valid by the service's own rules.
    expect(validateThresholds(thresholds)).toEqual([]);
    const continuity = artifact.noul['continuity'];
    expect(continuity).toBeDefined();
    if (continuity === undefined) return;

    const cache = createFeatureCache<FeatureBundle>({
      maxEntries: 10,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const base = {
      request: request(),
      tenantId: 'ten_test000001',
      policy: policy(),
      classifierEndpoints: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
      judgeVersion: 'test-judge:v1',
      estimateTokens: (text: string) => Math.ceil(text.length / 4),
      cache,
      signal: new AbortController().signal,
      deadlineAtMs: 60000,
      now: () => 0,
      thresholds,
    };

    // A judgment at the artifact threshold affirms and records the version.
    const affirmedRun = await understand({
      ...base,
      judge: judgeWith(continuity.threshold + 0.05),
    });
    expect(affirmedRun.continues).toBe(true);
    expect(affirmedRun.thresholdsVersion).toBe(thresholds.version);

    // Invalid thresholds are rejected by the service's own validator, so a
    // bad loader mapping cannot silently reinterpret judgments.
    expect(validateThresholds({ ...thresholds, noulThreshold: 1.5 })).toEqual([
      'noulThreshold must be in [0,1]',
    ]);

    // Just below the threshold, with the calibrated margin, is uncertain:
    // continuity must retain rather than treat it as a definite change.
    const uncertainPoint = continuity.threshold - continuity.margin / 2;
    const uncertainRun = await understand({
      ...base,
      cache: createFeatureCache<FeatureBundle>({ maxEntries: 10, maxBytes: 1 << 20, ttlMs: 60000 }),
      judge: judgeWith(uncertainPoint),
    });
    expect(uncertainRun.continues).toBe(false);
    expect(uncertainRun.uncertain).toBe(true);
  });
});
