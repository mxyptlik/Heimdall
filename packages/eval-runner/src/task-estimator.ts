// Calibrated task-cost estimator (T044). Fits transparent, task-conditioned
// cost/success estimates from observed whole-task traces (including failed
// attempts and their spend), evaluates them on a held-out split against the
// conservative admission-bound estimator, and records fallback rules for
// sparse or unsupported families.
//
// Honesty rules enforced here:
// - No target leakage: fitting refuses holdout rows and evaluation refuses
//   fit rows; both failures list the offending task ids.
// - Expected remaining cost, admission upper bound, and the actual bill are
//   separate fields; a fitted mean never masquerades as a bound.
// - Sparse groups fall back to a family-pooled estimate; unsupported families
//   stay baseline-only (the conservative estimator), never invented numbers.
// - Failed-attempt spend is included by construction; verification and
//   classifier overhead are counted once per task.
// - Money is exact nanos arithmetic; means round half-up at nanos precision.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import {
  compareDecimals,
  nanosToDecimalString,
  parseDecimalToNanos,
  type Money,
} from '@heimdall/contracts';
import { addSpend, renderTotals } from './money.js';
import { percentile, wilsonLowerBound } from './calibration.js';
import { canonicalJson } from './report.js';
import type { ConfigError } from './config.js';

export type ObservationKind = 'fixture' | 'recorded-live';
export type TraceSplit = 'fit' | 'holdout';

export interface TraceAttempt {
  readonly candidateId: string;
  readonly spend: Money | null;
  readonly errorCode: string | null;
  readonly retried: boolean;
}

export interface TaskObservation {
  readonly taskId: string;
  readonly family: string;
  readonly split: TraceSplit;
  readonly candidateId: string;
  /** Candidate served before a mid-task switch, when one happened. */
  readonly priorCandidate?: string;
  readonly completed: boolean;
  readonly recoveryRequests: number;
  readonly attempts: readonly TraceAttempt[];
  /** Caller-reported tool/verification cost for the whole task, when reported. */
  readonly verificationCost?: Money;
  /** Classifier overhead attributable to this task, when measured. */
  readonly classifierCost?: Money;
}

export interface TaskTraceDataset {
  readonly datasetVersion: string;
  readonly observationKind: ObservationKind;
  readonly provenance: string;
  readonly observations: readonly TaskObservation[];
}

export interface EstimatorParams {
  /** Minimum observations for a family × candidate group to be fitted directly. */
  readonly minGroupSamples: number;
  /** Minimum observations for a family to be pooled across candidates. */
  readonly minFamilySamples: number;
  /** Admission-bound quantile over observed task totals (0.5..1.0, nearest-rank). */
  readonly admissionQuantile: string;
  /** Maximum tolerated share of holdout under-predictions for a fitted group. */
  readonly maxUnderPredictionRate: string;
  /** Minimum MAE improvement over the conservative bound to claim a fitted win. */
  readonly minMaeImprovementRatio: string;
}

export interface EstimatorConfigFile {
  readonly estimatorId: string;
  readonly datasetFile: string;
  readonly outDir: string;
  readonly params: EstimatorParams;
  readonly fixedNow?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function err(file: string, field: string, reason: string): ConfigError {
  return { file, field, reason };
}

function decimal(value: unknown): boolean {
  return typeof value === 'string' && /^(0(\.\d{1,9})?|1(\.0{1,9})?)$/.test(value);
}

function money(value: unknown): boolean {
  return (
    isRecord(value) &&
    typeof value['currency'] === 'string' &&
    value['currency'].length === 3 &&
    typeof value['amount'] === 'string' &&
    /^\d{1,18}(\.\d{1,9})?$/.test(value['amount'] as string)
  );
}

/**
 * Split a dataset into its fit and holdout halves. The only sanctioned way to
 * feed the two functions: passing the whole dataset to either one is refused.
 */
export function splitTraceDataset(dataset: TaskTraceDataset): {
  readonly fit: TaskTraceDataset;
  readonly holdout: TaskTraceDataset;
} {
  return {
    fit: { ...dataset, observations: dataset.observations.filter((row) => row.split === 'fit') },
    holdout: {
      ...dataset,
      observations: dataset.observations.filter((row) => row.split === 'holdout'),
    },
  };
}

/** Validate one task-trace dataset. */
export function validateTraceDataset(
  value: unknown,
  file: string,
): { ok: true; value: TaskTraceDataset } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, '$', 'dataset must be an object')] };
  for (const field of ['datasetVersion', 'provenance']) {
    if (typeof value[field] !== 'string' || (value[field] as string).length === 0) {
      errors.push(err(file, field, 'must be a non-empty string'));
    }
  }
  if (value['observationKind'] !== 'fixture' && value['observationKind'] !== 'recorded-live') {
    errors.push(err(file, 'observationKind', "must be 'fixture' or 'recorded-live'"));
  }
  const observations = value['observations'];
  if (!Array.isArray(observations) || observations.length === 0) {
    errors.push(err(file, 'observations', 'must be a non-empty array'));
    return { ok: false, errors };
  }
  const ids = new Set<string>();
  observations.forEach((row: unknown, index: number) => {
    const field = `observations[${index}]`;
    if (!isRecord(row)) {
      errors.push(err(file, field, 'observation must be an object'));
      return;
    }
    const taskId = row['taskId'];
    if (typeof taskId !== 'string' || taskId.length === 0) {
      errors.push(err(file, `${field}.taskId`, 'must be non-empty'));
    } else if (ids.has(taskId)) {
      errors.push(
        err(file, `${field}.taskId`, `duplicate observation for ${JSON.stringify(taskId)}`),
      );
    } else {
      ids.add(taskId);
    }
    if (typeof row['family'] !== 'string' || (row['family'] as string).length === 0) {
      errors.push(err(file, `${field}.family`, 'must be non-empty'));
    }
    if (row['split'] !== 'fit' && row['split'] !== 'holdout') {
      errors.push(err(file, `${field}.split`, "must be 'fit' or 'holdout'"));
    }
    if (typeof row['candidateId'] !== 'string' || (row['candidateId'] as string).length === 0) {
      errors.push(err(file, `${field}.candidateId`, 'must be non-empty'));
    }
    if (row['priorCandidate'] !== undefined && typeof row['priorCandidate'] !== 'string') {
      errors.push(err(file, `${field}.priorCandidate`, 'must be a string when present'));
    }
    if (typeof row['completed'] !== 'boolean') {
      errors.push(err(file, `${field}.completed`, 'must be a boolean'));
    }
    if (!Number.isInteger(row['recoveryRequests']) || (row['recoveryRequests'] as number) < 0) {
      errors.push(err(file, `${field}.recoveryRequests`, 'must be a non-negative integer'));
    }
    if (row['verificationCost'] !== undefined && !money(row['verificationCost'])) {
      errors.push(err(file, `${field}.verificationCost`, 'must be a money object when present'));
    }
    if (row['classifierCost'] !== undefined && !money(row['classifierCost'])) {
      errors.push(err(file, `${field}.classifierCost`, 'must be a money object when present'));
    }
    const attempts = row['attempts'];
    if (!Array.isArray(attempts) || attempts.length === 0) {
      errors.push(err(file, `${field}.attempts`, 'must be a non-empty array'));
      return;
    }
    attempts.forEach((attempt: unknown, attemptIndex: number) => {
      const attemptField = `${field}.attempts[${attemptIndex}]`;
      if (!isRecord(attempt)) {
        errors.push(err(file, attemptField, 'attempt must be an object'));
        return;
      }
      if (
        typeof attempt['candidateId'] !== 'string' ||
        (attempt['candidateId'] as string).length === 0
      ) {
        errors.push(err(file, `${attemptField}.candidateId`, 'must be non-empty'));
      }
      if (attempt['spend'] !== null && !money(attempt['spend'])) {
        errors.push(err(file, `${attemptField}.spend`, 'must be money or null'));
      }
      if (attempt['errorCode'] !== null && typeof attempt['errorCode'] !== 'string') {
        errors.push(err(file, `${attemptField}.errorCode`, 'must be a string or null'));
      }
      if (typeof attempt['retried'] !== 'boolean') {
        errors.push(err(file, `${attemptField}.retried`, 'must be a boolean'));
      }
    });
  });
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: value as unknown as TaskTraceDataset };
}

/** Validate estimator parameters. */
export function validateEstimatorParams(
  value: unknown,
  file: string,
  field = 'params',
): { ok: true; value: EstimatorParams } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, field, 'must be an object')] };
  for (const key of ['minGroupSamples', 'minFamilySamples']) {
    if (!Number.isInteger(value[key]) || (value[key] as number) < 1) {
      errors.push(err(file, `${field}.${key}`, 'must be a positive integer'));
    }
  }
  const quantile = value['admissionQuantile'];
  if (!decimal(quantile) || Number(quantile) < 0.5) {
    errors.push(err(file, `${field}.admissionQuantile`, 'must be a decimal string in [0.5,1]'));
  }
  if (!decimal(value['maxUnderPredictionRate'])) {
    errors.push(err(file, `${field}.maxUnderPredictionRate`, 'must be a decimal string in [0,1]'));
  }
  if (!decimal(value['minMaeImprovementRatio'])) {
    errors.push(err(file, `${field}.minMaeImprovementRatio`, 'must be a decimal string in [0,1]'));
  }
  if (errors.length > 0) return { ok: false, errors };
  return {
    ok: true,
    value: {
      minGroupSamples: value['minGroupSamples'] as number,
      minFamilySamples: value['minFamilySamples'] as number,
      admissionQuantile: quantile as string,
      maxUnderPredictionRate: value['maxUnderPredictionRate'] as string,
      minMaeImprovementRatio: value['minMaeImprovementRatio'] as string,
    },
  };
}

/** Fixed statistical confidence for success-rate lower bounds. */
export const ESTIMATOR_CONFIDENCE = '0.90' as const;
/** Minimum switch observations before a measured switch loss is recorded. */
export const SWITCH_LOSS_MIN_SAMPLES = 2;

export interface FittedGroup {
  readonly candidateId: string;
  readonly samples: number;
  readonly successes: number;
  readonly successRate: string;
  readonly successRateLowerBound: string;
  readonly expectedAttempts: string;
  /** Mean observed total spend per task (attempts + verification + classifier), per currency. */
  readonly expectedCost: Record<string, string>;
  /** Quantile over observed task totals: the admission upper bound, never a mean. */
  readonly admissionBound: Record<string, string>;
  /** Total spend divided by successful tasks, per currency. */
  readonly costPerSuccess: Record<string, string>;
  /** Measured extra spend on tasks that switched candidate, when enough samples exist. */
  readonly switchLoss: Record<string, string> | null;
  readonly switchLossSamples: number;
  readonly unknownSpendSamples: number;
  readonly source: 'fitted' | 'family-pooled';
  readonly note: string;
}

export interface FamilyEstimate {
  readonly family: string;
  readonly fitSamples: number;
  readonly candidates: Record<string, FittedGroup>;
  readonly baselineOnlyCandidates: Record<string, string>;
}

export interface EstimatorArtifact {
  readonly artifactVersion: 'task-cost-estimator.v1';
  readonly estimatorId: string;
  readonly generatedAt: string;
  readonly status: 'fixture-provisional' | 'live-fitted';
  readonly datasetVersion: string;
  readonly datasetSha256: string;
  readonly provenance: string;
  readonly params: EstimatorParams;
  readonly confidence: typeof ESTIMATOR_CONFIDENCE;
  /** Mean classifier spend per observed task, when any observation measured it. */
  readonly classifierOverhead: Record<string, string> | null;
  readonly families: Record<string, FamilyEstimate>;
  readonly fallback: {
    readonly rule: string;
    readonly baselineOnlyFamilies: readonly string[];
  };
}

interface TaskTotal {
  readonly totals: Record<string, bigint>;
  readonly unknown: boolean;
}

/** Exact task total: every attempt once, plus verification and classifier overhead. */
function taskTotal(row: TaskObservation): TaskTotal {
  const totals: Record<string, bigint> = {};
  let unknown = false;
  for (const attempt of row.attempts) {
    if (attempt.spend === null) {
      unknown = true;
      continue;
    }
    if (addSpend(totals, { spend: attempt.spend }).unknown) unknown = true;
  }
  if (row.verificationCost !== undefined) {
    if (addSpend(totals, { spend: row.verificationCost }).unknown) unknown = true;
  }
  if (row.classifierCost !== undefined) {
    if (addSpend(totals, { spend: row.classifierCost }).unknown) unknown = true;
  }
  return { totals, unknown };
}

function meanNanos(total: bigint, count: number): bigint {
  if (count <= 0) return 0n;
  const divisor = BigInt(count);
  const quotient = total / divisor;
  const remainder = total % divisor;
  return remainder * 2n >= divisor ? quotient + 1n : quotient;
}

function currencyOf(totals: Record<string, bigint>): string | null {
  const keys = Object.keys(totals);
  return keys.length === 1 ? (keys[0] as string) : null;
}

function addMoneyMaps(
  base: Record<string, string>,
  extra: Record<string, string>,
): Record<string, string> | undefined {
  const out: Record<string, string> = { ...base };
  for (const [currency, amount] of Object.entries(extra)) {
    const current = out[currency];
    if (current === undefined) return undefined;
    const currentNanos = parseDecimalToNanos(current);
    const extraNanos = parseDecimalToNanos(amount);
    if (currentNanos === undefined || extraNanos === undefined) return undefined;
    out[currency] = nanosToDecimalString(currentNanos + extraNanos);
  }
  return out;
}

function fitGroup(
  rows: readonly TaskObservation[],
  params: EstimatorParams,
  source: 'fitted' | 'family-pooled',
  familyPool: readonly TaskObservation[],
): FittedGroup {
  const candidateId = rows[0]?.candidateId ?? 'unknown';
  const successes = rows.filter((row) => row.completed).length;
  const totals: Record<string, bigint> = {};
  const perTask: { total: Record<string, bigint>; unknown: boolean; switched: boolean }[] = [];
  let unknownSpendSamples = 0;
  let attemptsSum = 0;
  for (const row of rows) {
    attemptsSum += row.attempts.length;
    const total = taskTotal(row);
    if (total.unknown) unknownSpendSamples += 1;
    const switched = row.priorCandidate !== undefined && row.priorCandidate !== row.candidateId;
    perTask.push({ total: total.totals, unknown: total.unknown, switched });
    if (!total.unknown) {
      for (const [currency, nanos] of Object.entries(total.totals)) {
        totals[currency] = (totals[currency] ?? 0n) + nanos;
      }
    }
  }
  const knownRows = rows.length - unknownSpendSamples;
  const known = perTask.filter((entry) => !entry.unknown);
  const knownCount = Math.max(1, knownRows);
  const expectedCost: Record<string, string> = {};
  for (const [currency, nanos] of Object.entries(totals)) {
    expectedCost[currency] = nanosToDecimalString(meanNanos(nanos, knownCount));
  }
  // Admission bound: nearest-rank quantile over the known totals, per currency.
  // A family-pooled estimate widens the bound to the whole family's dispersion
  // (conservative), while the expected cost stays candidate-specific.
  const boundRows =
    source === 'family-pooled'
      ? familyPool
          .map((row) => taskTotal(row))
          .filter((total) => !total.unknown)
          .map((total) => total.totals)
      : known.map((entry) => entry.total);
  const admissionBound: Record<string, string> = {};
  const currencies = new Set(boundRows.flatMap((entry) => Object.keys(entry)));
  for (const currency of currencies) {
    const values = boundRows
      .map((entry) => entry[currency])
      .filter((value): value is bigint => value !== undefined)
      .map((value) => Number(value))
      .sort((a, b) => a - b);
    const quantile = percentile(values, Number(params.admissionQuantile) * 100);
    admissionBound[currency] = nanosToDecimalString(BigInt(Math.round(quantile)));
  }
  const costPerSuccess: Record<string, string> = {};
  for (const [currency, nanos] of Object.entries(totals)) {
    costPerSuccess[currency] = nanosToDecimalString(meanNanos(nanos, Math.max(1, successes)));
  }
  // Measured switch loss: switched rows minus same-candidate rows, floored at zero.
  const switched = known.filter((entry) => entry.switched);
  const same = known.filter((entry) => !entry.switched);
  let switchLoss: Record<string, string> | null = null;
  if (switched.length >= SWITCH_LOSS_MIN_SAMPLES && same.length >= 1) {
    const loss: Record<string, string> = {};
    let positive = false;
    for (const currency of currencies) {
      const switchedMean = meanNanos(
        switched.reduce((sum, entry) => sum + (entry.total[currency] ?? 0n), 0n),
        switched.length,
      );
      const sameMean = meanNanos(
        same.reduce((sum, entry) => sum + (entry.total[currency] ?? 0n), 0n),
        same.length,
      );
      const delta = switchedMean - sameMean;
      loss[currency] = nanosToDecimalString(delta > 0n ? delta : 0n);
      if (delta > 0n) positive = true;
    }
    switchLoss = positive ? loss : null;
  }
  return {
    candidateId,
    samples: rows.length,
    successes,
    successRate: rate(successes, rows.length),
    successRateLowerBound: wilsonLowerBound(successes, rows.length, ESTIMATOR_CONFIDENCE).toFixed(
      4,
    ),
    expectedAttempts: (attemptsSum / rows.length).toFixed(2),
    expectedCost,
    admissionBound,
    costPerSuccess,
    switchLoss,
    switchLossSamples: switched.length,
    unknownSpendSamples,
    source,
    note:
      source === 'fitted'
        ? `${rows.length} fit observations`
        : `family-pooled: own rows ${rows.length}, family pool ${familyPool.length}`,
  };
}

function rate(numerator: number, denominator: number): string {
  if (denominator <= 0) return '0.0000';
  return (numerator / denominator).toFixed(4);
}

/**
 * Fit the estimator artifact from the fit split only. Holdout rows are
 * refused loudly: target leakage is a fitting bug, not a data quirk.
 */
export function fitEstimator(args: {
  readonly estimatorId: string;
  readonly dataset: TaskTraceDataset;
  readonly params: EstimatorParams;
  readonly datasetSha256: string;
  readonly generatedAt: string;
}): EstimatorArtifact {
  const { estimatorId, dataset, params, datasetSha256, generatedAt } = args;
  const leaked = dataset.observations.filter((row) => row.split === 'holdout');
  if (leaked.length > 0) {
    throw new Error(
      `fitEstimator refused holdout rows (target leakage): ${leaked.map((row) => row.taskId).join(', ')}`,
    );
  }
  const fitRows = dataset.observations;
  const families = new Map<string, TaskObservation[]>();
  for (const row of fitRows) {
    const list = families.get(row.family) ?? [];
    list.push(row);
    families.set(row.family, list);
  }
  const classifierTotals: Record<string, bigint> = {};
  let classifierSamples = 0;
  for (const row of fitRows) {
    if (row.classifierCost === undefined) continue;
    classifierSamples += 1;
    addSpend(classifierTotals, { spend: row.classifierCost });
  }
  const classifierOverhead: Record<string, string> | null =
    classifierSamples === 0
      ? null
      : Object.fromEntries(
          Object.entries(classifierTotals).map(([currency, nanos]) => [
            currency,
            nanosToDecimalString(meanNanos(nanos, classifierSamples)),
          ]),
        );
  const estimates: Record<string, FamilyEstimate> = {};
  const baselineOnlyFamilies: string[] = [];
  for (const family of [...families.keys()].sort()) {
    const familyRows = families.get(family) ?? [];
    const byCandidate = new Map<string, TaskObservation[]>();
    for (const row of familyRows) {
      const list = byCandidate.get(row.candidateId) ?? [];
      list.push(row);
      byCandidate.set(row.candidateId, list);
    }
    const candidates: Record<string, FittedGroup> = {};
    const baselineOnly: Record<string, string> = {};
    for (const candidateId of [...byCandidate.keys()].sort()) {
      const rows = byCandidate.get(candidateId) ?? [];
      const knownRows = rows.filter((row) => !taskTotal(row).unknown);
      if (knownRows.length === 0) {
        baselineOnly[candidateId] = 'every observation has unknown spend';
        continue;
      }
      if (rows.length >= params.minGroupSamples) {
        candidates[candidateId] = fitGroup(rows, params, 'fitted', familyRows);
        continue;
      }
      if (familyRows.length >= params.minFamilySamples) {
        candidates[candidateId] = fitGroup(rows, params, 'family-pooled', familyRows);
        continue;
      }
      baselineOnly[candidateId] =
        `only ${rows.length} observation(s) and family has ${familyRows.length}, below minFamilySamples ${params.minFamilySamples}`;
    }
    if (Object.keys(candidates).length === 0) baselineOnlyFamilies.push(family);
    estimates[family] = {
      family,
      fitSamples: familyRows.length,
      candidates,
      baselineOnlyCandidates: baselineOnly,
    };
  }
  const status: EstimatorArtifact['status'] =
    dataset.observationKind === 'recorded-live' ? 'live-fitted' : 'fixture-provisional';
  return {
    artifactVersion: 'task-cost-estimator.v1',
    estimatorId,
    generatedAt,
    status,
    datasetVersion: dataset.datasetVersion,
    datasetSha256,
    provenance: dataset.provenance,
    params,
    confidence: ESTIMATOR_CONFIDENCE,
    classifierOverhead,
    families: estimates,
    fallback: {
      rule: 'Groups without a fitted entry, and groups whose holdout evaluation does not beat the conservative bound, use the T011 conservative estimator; callers add the estimated switching cost when no measured switch loss exists.',
      baselineOnlyFamilies: baselineOnlyFamilies.sort(),
    },
  };
}

export interface EstimateQuery {
  readonly family: string;
  readonly candidateId: string;
  readonly priorCandidate?: string;
}

export type EstimateOutcome =
  | {
      readonly ok: true;
      readonly source: 'fitted' | 'family-pooled';
      readonly expectedRemainingCost: Record<string, string>;
      readonly admissionUpperBound: Record<string, string>;
      readonly costPerSuccess: Record<string, string>;
      readonly successRateLowerBound: string;
      readonly expectedAttempts: string;
      readonly switchLossApplied: Record<string, string> | null;
    }
  | { readonly ok: false; readonly reason: string };

/**
 * Estimate one task's cost for a candidate. Returns the expected remaining
 * cost (with measured switch loss when the candidate differs from the prior)
 * and the admission upper bound as separate fields. Unsupported families and
 * baseline-only candidates return a reason instead of a number.
 */
export function estimateTaskCost(
  artifact: EstimatorArtifact,
  query: EstimateQuery,
): EstimateOutcome {
  const family = artifact.families[query.family];
  if (family === undefined) {
    return {
      ok: false,
      reason: `unsupported family ${JSON.stringify(query.family)}: baseline-only`,
    };
  }
  const group = family.candidates[query.candidateId];
  if (group === undefined) {
    const why = family.baselineOnlyCandidates[query.candidateId];
    return {
      ok: false,
      reason:
        why === undefined
          ? `candidate ${JSON.stringify(query.candidateId)} has no fit observations in family ${JSON.stringify(query.family)}`
          : `baseline-only candidate ${JSON.stringify(query.candidateId)}: ${why}`,
    };
  }
  const switching =
    query.priorCandidate !== undefined && query.priorCandidate !== query.candidateId;
  let expected = group.expectedCost;
  let applied: Record<string, string> | null = null;
  if (switching && group.switchLoss !== null) {
    const withLoss = addMoneyMaps(group.expectedCost, group.switchLoss);
    if (withLoss === undefined) {
      return { ok: false, reason: 'switch loss currency does not match the fitted cost currency' };
    }
    expected = withLoss;
    applied = group.switchLoss;
  }
  return {
    ok: true,
    source: group.source,
    expectedRemainingCost: expected,
    admissionUpperBound: group.admissionBound,
    costPerSuccess: group.costPerSuccess,
    successRateLowerBound: group.successRateLowerBound,
    expectedAttempts: group.expectedAttempts,
    switchLossApplied: applied,
  };
}

export interface GroupEvaluation {
  readonly family: string;
  readonly candidateId: string;
  readonly source: 'fitted' | 'family-pooled';
  readonly holdoutSamples: number;
  readonly costSamples: number;
  readonly predictedExpectedCost: Record<string, string>;
  readonly admissionUpperBound: Record<string, string>;
  readonly maeFitted: Record<string, string> | null;
  readonly maeConservative: Record<string, string> | null;
  readonly maeImprovementRatio: string | null;
  readonly underPredictions: number;
  readonly underPredictionRate: string;
  readonly successBrier: string;
  readonly verdict: 'beats-baseline' | 'does-not-beat' | 'insufficient-evidence';
  readonly reasons: readonly string[];
}

export interface EstimatorEvaluation {
  readonly evaluationVersion: 'task-cost-estimator-evaluation.v1';
  readonly estimatorId: string;
  readonly generatedAt: string;
  readonly datasetSha256: string;
  readonly groups: readonly GroupEvaluation[];
  readonly baselineOnlyRows: readonly string[];
  readonly overall: {
    readonly beats: number;
    readonly doesNotBeat: number;
    readonly insufficient: number;
    readonly statement: string;
  };
}

function meanOf(values: bigint[]): string | null {
  if (values.length === 0) return null;
  return nanosToDecimalString(
    meanNanos(
      values.reduce((sum, value) => sum + value, 0n),
      values.length,
    ),
  );
}

/**
 * Evaluate fitted estimates on the holdout split. Fit rows are refused: an
 * estimate scored on its own training rows proves nothing.
 */
export function evaluateEstimator(args: {
  readonly artifact: EstimatorArtifact;
  readonly dataset: TaskTraceDataset;
  readonly generatedAt: string;
}): EstimatorEvaluation {
  const { artifact, dataset, generatedAt } = args;
  const leaked = dataset.observations.filter((row) => row.split === 'fit');
  if (leaked.length > 0) {
    throw new Error(
      `evaluateEstimator refused fit rows (evaluation must stay held out): ${leaked.map((row) => row.taskId).join(', ')}`,
    );
  }
  const groups = new Map<
    string,
    { family: string; candidateId: string; rows: TaskObservation[] }
  >();
  const baselineOnlyRows: string[] = [];
  for (const row of dataset.observations) {
    const family = artifact.families[row.family];
    const group = family?.candidates[row.candidateId];
    if (group === undefined) {
      baselineOnlyRows.push(row.taskId);
      continue;
    }
    const key = `${row.family}::${row.candidateId}`;
    const entry = groups.get(key) ?? { family: row.family, candidateId: row.candidateId, rows: [] };
    entry.rows.push(row);
    groups.set(key, entry);
  }
  const results: GroupEvaluation[] = [];
  for (const key of [...groups.keys()].sort()) {
    const entry = groups.get(key);
    if (entry === undefined) continue;
    const group = artifact.families[entry.family]?.candidates[entry.candidateId];
    if (group === undefined) continue;
    const perCurrencyErrors: Record<string, { fitted: bigint[]; conservative: bigint[] }> = {};
    let underPredictions = 0;
    let costSamples = 0;
    let brierSum = 0;
    for (const row of entry.rows) {
      const total = taskTotal(row);
      if (!total.unknown) {
        costSamples += 1;
        for (const [currency, actual] of Object.entries(total.totals)) {
          const predicted = parseDecimalToNanos(group.expectedCost[currency] ?? '');
          const bound = parseDecimalToNanos(group.admissionBound[currency] ?? '');
          if (predicted === undefined || bound === undefined) continue;
          const bucket = (perCurrencyErrors[currency] ??= { fitted: [], conservative: [] });
          bucket.fitted.push(actual > predicted ? actual - predicted : predicted - actual);
          bucket.conservative.push(actual > bound ? actual - bound : bound - actual);
          if (actual > bound) underPredictions += 1;
        }
      }
      const p = Number(group.successRate);
      const observed = row.completed ? 1 : 0;
      brierSum += (p - observed) ** 2;
    }
    const maeFitted: Record<string, string> = {};
    const maeConservative: Record<string, string> = {};
    let worstImprovement: number | null = null;
    let improvementKnown = false;
    for (const [currency, bucket] of Object.entries(perCurrencyErrors)) {
      const fitted = meanOf(bucket.fitted);
      const conservative = meanOf(bucket.conservative);
      if (fitted !== null) maeFitted[currency] = fitted;
      if (conservative !== null) maeConservative[currency] = conservative;
      const conservativeNanos = parseDecimalToNanos(conservative ?? '');
      const fittedNanos = parseDecimalToNanos(fitted ?? '');
      if (conservativeNanos !== undefined && fittedNanos !== undefined && conservativeNanos > 0n) {
        const improvement = Number(conservativeNanos - fittedNanos) / Number(conservativeNanos);
        improvementKnown = true;
        worstImprovement =
          worstImprovement === null ? improvement : Math.min(worstImprovement, improvement);
      }
    }
    const underPredictionRate = rate(underPredictions, Math.max(1, costSamples));
    const successBrier = (brierSum / Math.max(1, entry.rows.length)).toFixed(4);
    const reasons: string[] = [];
    let verdict: GroupEvaluation['verdict'];
    if (costSamples === 0) {
      verdict = 'insufficient-evidence';
      reasons.push('no holdout observation carries a known cost total');
    } else if (!improvementKnown) {
      verdict = 'does-not-beat';
      reasons.push('conservative bound is already exact on the holdout; no improvement to claim');
    } else if (compareDecimals(underPredictionRate, artifact.params.maxUnderPredictionRate) === 1) {
      verdict = 'does-not-beat';
      reasons.push(
        `under-prediction rate ${underPredictionRate} exceeds ${artifact.params.maxUnderPredictionRate}`,
      );
    } else if (
      compareDecimals(
        (worstImprovement as number).toFixed(4),
        artifact.params.minMaeImprovementRatio,
      ) === -1
    ) {
      verdict = 'does-not-beat';
      reasons.push(
        `MAE improvement ${(worstImprovement as number).toFixed(4)} is below ${artifact.params.minMaeImprovementRatio}`,
      );
    } else {
      verdict = 'beats-baseline';
      reasons.push(
        `MAE improvement ${(worstImprovement as number).toFixed(4)}, under-prediction rate ${underPredictionRate}`,
      );
    }
    results.push({
      family: entry.family,
      candidateId: entry.candidateId,
      source: group.source,
      holdoutSamples: entry.rows.length,
      costSamples,
      predictedExpectedCost: group.expectedCost,
      admissionUpperBound: group.admissionBound,
      maeFitted: Object.keys(maeFitted).length === 0 ? null : maeFitted,
      maeConservative: Object.keys(maeConservative).length === 0 ? null : maeConservative,
      maeImprovementRatio: improvementKnown ? (worstImprovement as number).toFixed(4) : null,
      underPredictions,
      underPredictionRate,
      successBrier,
      verdict,
      reasons,
    });
  }
  const beats = results.filter((entry) => entry.verdict === 'beats-baseline').length;
  const doesNotBeat = results.filter((entry) => entry.verdict === 'does-not-beat').length;
  const insufficient = results.filter((entry) => entry.verdict === 'insufficient-evidence').length;
  return {
    evaluationVersion: 'task-cost-estimator-evaluation.v1',
    estimatorId: artifact.estimatorId,
    generatedAt,
    datasetSha256: artifact.datasetSha256,
    groups: results,
    baselineOnlyRows: baselineOnlyRows.sort(),
    overall: {
      beats,
      doesNotBeat,
      insufficient,
      statement:
        beats === 0
          ? 'No fitted group beats the conservative estimator on this holdout; all groups stay baseline-only until live evidence changes that.'
          : `${beats} fitted group(s) beat the conservative estimator; ${doesNotBeat} must stay baseline-only and ${insufficient} lack holdout cost evidence.`,
    },
  };
}

/** Canonical JSON for the estimator artifact. */
export function renderEstimatorJson(artifact: EstimatorArtifact): string {
  return canonicalJson(artifact);
}

/** Markdown companion for the estimator artifact. */
export function renderEstimatorMarkdown(artifact: EstimatorArtifact): string {
  const lines: string[] = [];
  lines.push(`# Task-cost estimator ${artifact.estimatorId}`);
  lines.push('');
  lines.push(
    `- Status: **${artifact.status}**; generated at ${artifact.generatedAt}; dataset ${artifact.datasetVersion} (sha256 ${artifact.datasetSha256.slice(0, 16)}…).`,
  );
  lines.push(`- ${artifact.provenance}`);
  lines.push(
    `- Confidence ${artifact.confidence}; classifier overhead per task: ${
      artifact.classifierOverhead === null
        ? 'not measured'
        : Object.entries(artifact.classifierOverhead)
            .map(([currency, amount]) => `${amount} ${currency}`)
            .join(' + ')
    }.`,
  );
  lines.push(`- Fallback: ${artifact.fallback.rule}`);
  lines.push('');
  lines.push(
    '| Family | Candidate | Source | Samples | Success (LB) | Expected attempts | Expected cost | Admission bound | Cost/success | Switch loss (n) |',
  );
  lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |');
  for (const family of Object.keys(artifact.families).sort()) {
    const entry = artifact.families[family];
    if (entry === undefined) continue;
    for (const candidateId of Object.keys(entry.candidates).sort()) {
      const group = entry.candidates[candidateId];
      if (group === undefined) continue;
      const render = (map: Record<string, string>): string =>
        Object.entries(map)
          .map(([currency, amount]) => `${amount} ${currency}`)
          .join(' + ') || 'unknown';
      lines.push(
        `| ${family} | ${candidateId} | ${group.source} | ${group.samples} | ${group.successRate} (${group.successRateLowerBound}) | ${group.expectedAttempts} | ${render(group.expectedCost)} | ${render(group.admissionBound)} | ${render(group.costPerSuccess)} | ${group.switchLoss === null ? '—' : `${render(group.switchLoss)} (${group.switchLossSamples})`} |`,
      );
    }
    for (const [candidateId, reason] of Object.entries(entry.baselineOnlyCandidates)) {
      lines.push(`| ${family} | ${candidateId} | baseline-only | — | — | — | — | — | — | — |`);
      lines.push(`| ^ | ^ | reason | ${reason} | | | | | | |`);
    }
  }
  lines.push('');
  return `${lines.join('\n')}\n`;
}

/** Canonical JSON for the evaluation. */
export function renderEvaluationJson(evaluation: EstimatorEvaluation): string {
  return canonicalJson(evaluation);
}

/** Markdown companion for the evaluation. */
export function renderEvaluationMarkdown(evaluation: EstimatorEvaluation): string {
  const lines: string[] = [];
  lines.push(`# Estimator evaluation ${evaluation.estimatorId}`);
  lines.push('');
  lines.push(
    `- Generated at ${evaluation.generatedAt}; dataset sha256 ${evaluation.datasetSha256.slice(0, 16)}….`,
  );
  lines.push(`- ${evaluation.overall.statement}`);
  lines.push('');
  lines.push(
    '| Family | Candidate | Holdout | Cost samples | MAE fitted | MAE conservative | Improvement | Under-predictions | Brier | Verdict |',
  );
  lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |');
  for (const group of evaluation.groups) {
    const render = (map: Record<string, string> | null): string =>
      map === null
        ? 'n/a'
        : Object.entries(map)
            .map(([currency, amount]) => `${amount} ${currency}`)
            .join(' + ');
    lines.push(
      `| ${group.family} | ${group.candidateId} | ${group.holdoutSamples} | ${group.costSamples} | ${render(group.maeFitted)} | ${render(group.maeConservative)} | ${group.maeImprovementRatio ?? 'n/a'} | ${group.underPredictions} (${group.underPredictionRate}) | ${group.successBrier} | ${group.verdict} |`,
    );
  }
  if (evaluation.baselineOnlyRows.length > 0) {
    lines.push('');
    lines.push(
      `Holdout rows with no fitted group (baseline-only): ${evaluation.baselineOnlyRows.join(', ')}.`,
    );
  }
  lines.push('');
  return `${lines.join('\n')}\n`;
}

/** Validate the estimator config file. */
export function validateEstimatorConfig(
  value: unknown,
  file: string,
): { ok: true; value: EstimatorConfigFile } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, '$', 'config must be an object')] };
  for (const field of ['estimatorId', 'datasetFile', 'outDir']) {
    if (typeof value[field] !== 'string' || (value[field] as string).length === 0) {
      errors.push(err(file, field, 'must be a non-empty string'));
    }
  }
  const params = validateEstimatorParams(value['params'], file);
  if (!params.ok) errors.push(...params.errors);
  if (value['fixedNow'] !== undefined && Number.isNaN(Date.parse(value['fixedNow'] as string))) {
    errors.push(err(file, 'fixedNow', 'must be an ISO timestamp when present'));
  }
  if (errors.length > 0 || !params.ok) return { ok: false, errors };
  return {
    ok: true,
    value: {
      estimatorId: value['estimatorId'] as string,
      datasetFile: value['datasetFile'] as string,
      outDir: value['outDir'] as string,
      params: params.value,
      ...(typeof value['fixedNow'] === 'string' ? { fixedNow: value['fixedNow'] as string } : {}),
    },
  };
}

/** Load and validate the trace dataset a config names. */
export function loadTraceDataset(
  config: EstimatorConfigFile,
  configDir: string,
): { ok: true; value: TaskTraceDataset; sha256: string } | { ok: false; errors: ConfigError[] } {
  const datasetPath = resolve(configDir, config.datasetFile);
  let raw: string;
  try {
    raw = readFileSync(datasetPath, 'utf8');
  } catch (error) {
    return {
      ok: false,
      errors: [
        err(
          datasetPath,
          '$',
          `cannot read dataset: ${error instanceof Error ? error.message : String(error)}`,
        ),
      ],
    };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw) as unknown;
  } catch (error) {
    return {
      ok: false,
      errors: [
        err(
          datasetPath,
          '$',
          `invalid JSON: ${error instanceof Error ? error.message : String(error)}`,
        ),
      ],
    };
  }
  const validated = validateTraceDataset(parsed, datasetPath);
  if (!validated.ok) return validated;
  return {
    ok: true,
    value: validated.value,
    sha256: createHash('sha256').update(raw).digest('hex'),
  };
}

export interface ReportConversionInputs {
  readonly report: {
    readonly runId: string;
    readonly mode: string;
    readonly results: readonly {
      readonly taskId: string;
      readonly status: string;
      readonly attempts: readonly {
        readonly candidateId: string;
        readonly spend?: { readonly currency: string; readonly amount: string };
        readonly error?: { readonly code: string };
        readonly retried: boolean;
      }[];
    }[];
  };
  readonly tasks: readonly { readonly id: string; readonly family: string }[];
  readonly splitOf: (taskId: string) => TraceSplit;
}

/**
 * Convert an evaluation report into task-trace observations. The runner
 * measures attempt spend; verification and classifier overhead are absent
 * unless a feedback join supplies them (documented limitation).
 */
export function observationsFromReport(inputs: ReportConversionInputs): TaskTraceDataset {
  const familyOf = new Map(inputs.tasks.map((task) => [task.id, task.family] as const));
  const observations: TaskObservation[] = [];
  for (const result of inputs.report.results) {
    const family = familyOf.get(result.taskId);
    if (family === undefined) continue;
    observations.push({
      taskId: result.taskId,
      family,
      split: inputs.splitOf(result.taskId),
      candidateId: result.attempts[0]?.candidateId ?? 'unknown',
      completed: result.status === 'completed',
      recoveryRequests: result.attempts.filter((attempt) => attempt.retried).length,
      attempts: result.attempts.map((attempt) => ({
        candidateId: attempt.candidateId,
        spend: attempt.spend ?? null,
        errorCode: attempt.error?.code ?? null,
        retried: attempt.retried,
      })),
    });
  }
  return {
    datasetVersion: 'task-traces.converted.v1',
    observationKind: inputs.report.mode === 'live' ? 'recorded-live' : 'fixture',
    provenance: `Converted from evaluation report ${inputs.report.runId} (${inputs.report.mode} mode); attempt spend only, no verification or classifier overhead.`,
    observations,
  };
}
