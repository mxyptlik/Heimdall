// Classifier calibration (T042). Turns held-out observations into
// confusion/calibration metrics, latency distributions, and versioned
// decision thresholds bound to one exact interpretation revision set.
//
// Honesty rules enforced here:
// - Observations carry their provenance; fixture data yields a
//   `fixture-provisional` artifact, live observations a `live-calibrated`
//   one. The two are never conflated.
// - A threshold is enabled only when the data supports it: the Wilson lower
//   bound of its precision must meet the target over a minimum number of
//   affirmed cases, and the resulting abstention must stay within bounds.
//   Otherwise the question is reported unresolved — no invented number.
// - The uncertainty margin is proposed only from observed under-performance
//   of the band zone; when no band qualifies, the margin is zero with a
//   recorded reason.
// - Rubric/model/projector changes make an artifact stale; feature-cache
//   keys bind the artifact version, so cached mapped bundles never survive
//   a recalibration.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { canonicalJson } from './report.js';
import type { ConfigError } from './config.js';

/** Observation provenance. Fixture runs are never production evidence. */
export type ObservationKind = 'fixture' | 'recorded-live';

export interface CalibrationTargets {
  /** Required Wilson lower bound of precision for an enabled threshold (decimal 0..1). */
  readonly minPrecision: string;
  /** Maximum share of cases an enabled threshold may declare uncertain (decimal 0..1). */
  readonly maxAbstention: string;
  /** Statistical confidence for the Wilson bound. Fixed z values, no interpolation. */
  readonly confidence: '0.90' | '0.95' | '0.99';
  /** Minimum affirmed cases at a candidate threshold. */
  readonly minAffirmedCases: number;
  /** Minimum in-band cases for a margin proposal. */
  readonly minBandCases: number;
}

export interface NoulCalibrationCase {
  readonly id: string;
  readonly question: string;
  readonly kind: 'noul';
  readonly language: string;
  readonly slice: string;
  readonly latencyMs: number;
  readonly probability: number;
  readonly gold: boolean;
  readonly notes?: string;
}

export interface ChoiceCalibrationCase {
  readonly id: string;
  readonly question: string;
  readonly kind: 'choice';
  readonly language: string;
  readonly slice: string;
  readonly latencyMs: number;
  readonly distribution: readonly { readonly option: string; readonly probability: number }[];
  readonly goldOption: string;
  readonly notes?: string;
}

export type CalibrationCase = NoulCalibrationCase | ChoiceCalibrationCase;

export interface CalibrationDataset {
  readonly datasetVersion: string;
  readonly observationKind: ObservationKind;
  readonly engine: string;
  readonly model: string;
  readonly projectorVersion: string;
  /** Every calibrated rubric's version, including questions with no cases in this dataset. */
  readonly rubricVersions: Readonly<Record<string, string>>;
  readonly provenance: string;
  readonly cases: readonly CalibrationCase[];
}

export interface CalibrationConfig {
  readonly calibrationId: string;
  readonly datasetFile: string;
  readonly outDir: string;
  readonly targets: CalibrationTargets;
  /** Fixed ISO timestamp for deterministic fixture artifacts; absent in live runs. */
  readonly fixedNow?: string;
}

const Z_VALUES: Readonly<Record<CalibrationTargets['confidence'], number>> = {
  '0.90': 1.6448536269514722,
  '0.95': 1.959963984540054,
  '0.99': 2.5758293035489004,
};

const DEFAULT_TARGETS: Omit<CalibrationTargets, 'minPrecision'> = {
  maxAbstention: '0.25',
  confidence: '0.95',
  minAffirmedCases: 5,
  minBandCases: 5,
};

const THRESHOLD_MIN = 0.5;
const THRESHOLD_MAX = 0.95;
const MARGIN_MAX = 0.2;
const STEP = 0.01;
const MIN_SLICE_CASES = 5;
/** Grid arithmetic is exact to hundredths so band membership is deterministic. */
const EPSILON = 1e-9;

function hundredths(value: number): number {
  return Math.round(value * 100) / 100;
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

function inUnitInterval(value: number): boolean {
  return Number.isFinite(value) && value >= 0 && value <= 1;
}

/** Parse a validated decimal string to a number in [0,1]. */
function unit(value: string): number {
  return Number(value);
}

/** Metric decimal rendering: four fixed places, deterministic bytes. */
function rate(numerator: number, denominator: number): string | null {
  if (denominator <= 0) return null;
  return (numerator / denominator).toFixed(4);
}

/** Wilson score-interval lower bound for a binomial proportion. */
export function wilsonLowerBound(
  successes: number,
  n: number,
  confidence: CalibrationTargets['confidence'],
): number {
  if (n <= 0) return 0;
  const z = Z_VALUES[confidence];
  const p = successes / n;
  const denominator = 1 + (z * z) / n;
  const center = (p + (z * z) / (2 * n)) / denominator;
  const halfWidth = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / denominator;
  return Math.max(0, center - halfWidth);
}

/** Parse and validate a calibration dataset. Returns human-readable violations. */
export function validateCalibrationDataset(
  value: unknown,
  file: string,
): { ok: true; value: CalibrationDataset } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, '$', 'dataset must be an object')] };
  const strings: [string, string][] = [
    ['datasetVersion', 'datasetVersion'],
    ['engine', 'engine'],
    ['model', 'model'],
    ['projectorVersion', 'projectorVersion'],
    ['provenance', 'provenance'],
  ];
  for (const [field] of strings) {
    if (typeof value[field] !== 'string' || (value[field] as string).length === 0) {
      errors.push(err(file, field, 'must be a non-empty string'));
    }
  }
  if (value['observationKind'] !== 'fixture' && value['observationKind'] !== 'recorded-live') {
    errors.push(err(file, 'observationKind', "must be 'fixture' or 'recorded-live'"));
  }
  const rubricVersions = value['rubricVersions'];
  if (!isRecord(rubricVersions) || Object.keys(rubricVersions).length === 0) {
    errors.push(err(file, 'rubricVersions', 'must map every calibrated rubric to its version'));
  } else {
    for (const [name, version] of Object.entries(rubricVersions)) {
      if (name.length === 0 || typeof version !== 'string' || version.length === 0) {
        errors.push(err(file, `rubricVersions.${name}`, 'must be a non-empty version string'));
      }
    }
  }
  const cases = value['cases'];
  if (!Array.isArray(cases) || cases.length === 0) {
    errors.push(err(file, 'cases', 'must be a non-empty array'));
    return { ok: false, errors };
  }
  const ids = new Set<string>();
  cases.forEach((entry, index) => {
    const field = `cases[${index}]`;
    if (!isRecord(entry)) {
      errors.push(err(file, field, 'case must be an object'));
      return;
    }
    const id = entry['id'];
    if (typeof id !== 'string' || id.length === 0) {
      errors.push(err(file, `${field}.id`, 'must be a non-empty string'));
    } else if (ids.has(id)) {
      errors.push(err(file, `${field}.id`, `duplicate case id ${JSON.stringify(id)}`));
    } else {
      ids.add(id);
    }
    const question = entry['question'];
    if (typeof question !== 'string' || question.length === 0) {
      errors.push(err(file, `${field}.question`, 'must name a rubric'));
    } else if (isRecord(rubricVersions) && rubricVersions[question] === undefined) {
      errors.push(
        err(
          file,
          `${field}.question`,
          `question ${JSON.stringify(question)} has no rubric version binding`,
        ),
      );
    }
    if (typeof entry['language'] !== 'string' || (entry['language'] as string).length === 0) {
      errors.push(err(file, `${field}.language`, 'must be a language tag'));
    }
    if (typeof entry['slice'] !== 'string' || (entry['slice'] as string).length === 0) {
      errors.push(err(file, `${field}.slice`, 'must name a slice'));
    }
    if (!Number.isFinite(entry['latencyMs']) || (entry['latencyMs'] as number) < 0) {
      errors.push(err(file, `${field}.latencyMs`, 'must be a non-negative number'));
    }
    if (entry['kind'] === 'noul') {
      if (!inUnitInterval(entry['probability'] as number)) {
        errors.push(err(file, `${field}.probability`, 'must be in [0,1]'));
      }
      if (typeof entry['gold'] !== 'boolean') {
        errors.push(err(file, `${field}.gold`, 'must be a boolean'));
      }
      return;
    }
    if (entry['kind'] === 'choice') {
      const distribution = entry['distribution'];
      if (!Array.isArray(distribution) || distribution.length < 2) {
        errors.push(err(file, `${field}.distribution`, 'must list at least two options'));
        return;
      }
      let total = 0;
      const options = new Set<string>();
      distribution.forEach((option: unknown, optionIndex: number) => {
        if (!isRecord(option)) {
          errors.push(
            err(file, `${field}.distribution[${optionIndex}]`, 'entry must be an object'),
          );
          return;
        }
        if (typeof option['option'] !== 'string' || (option['option'] as string).length === 0) {
          errors.push(
            err(file, `${field}.distribution[${optionIndex}].option`, 'must name the option'),
          );
        } else {
          options.add(option['option'] as string);
        }
        if (!inUnitInterval(option['probability'] as number)) {
          errors.push(
            err(file, `${field}.distribution[${optionIndex}].probability`, 'must be in [0,1]'),
          );
        } else {
          total += option['probability'] as number;
        }
      });
      if (Math.abs(total - 1) > 1e-6) {
        errors.push(
          err(file, `${field}.distribution`, 'probabilities must sum to 1 within tolerance'),
        );
      }
      const goldOption = entry['goldOption'];
      if (typeof goldOption !== 'string' || !options.has(goldOption)) {
        errors.push(err(file, `${field}.goldOption`, 'must name one of the distribution options'));
      }
      return;
    }
    errors.push(err(file, `${field}.kind`, "must be 'noul' or 'choice'"));
  });
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: value as unknown as CalibrationDataset };
}

/** Parse and validate a calibration config. */
export function validateCalibrationConfig(
  value: unknown,
  file: string,
): { ok: true; value: CalibrationConfig } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, '$', 'config must be an object')] };
  for (const field of ['calibrationId', 'datasetFile', 'outDir']) {
    if (typeof value[field] !== 'string' || (value[field] as string).length === 0) {
      errors.push(err(file, field, 'must be a non-empty string'));
    }
  }
  const targets = value['targets'];
  if (!isRecord(targets)) {
    errors.push(err(file, 'targets', 'targets must be an object'));
    return { ok: false, errors };
  }
  if (!decimal(targets['minPrecision'])) {
    errors.push(err(file, 'targets.minPrecision', 'must be a decimal string in [0,1]'));
  }
  const maxAbstention = targets['maxAbstention'] ?? DEFAULT_TARGETS.maxAbstention;
  if (!decimal(maxAbstention)) {
    errors.push(err(file, 'targets.maxAbstention', 'must be a decimal string in [0,1]'));
  }
  const confidence = targets['confidence'] ?? DEFAULT_TARGETS.confidence;
  if (confidence !== '0.90' && confidence !== '0.95' && confidence !== '0.99') {
    errors.push(
      err(file, 'targets.confidence', "must be '0.90', '0.95', or '0.99' (fixed z values)"),
    );
  }
  const minAffirmedCases = targets['minAffirmedCases'] ?? DEFAULT_TARGETS.minAffirmedCases;
  if (!Number.isInteger(minAffirmedCases) || (minAffirmedCases as number) < 3) {
    errors.push(err(file, 'targets.minAffirmedCases', 'must be an integer >= 3'));
  }
  const minBandCases = targets['minBandCases'] ?? DEFAULT_TARGETS.minBandCases;
  if (!Number.isInteger(minBandCases) || (minBandCases as number) < 3) {
    errors.push(err(file, 'targets.minBandCases', 'must be an integer >= 3'));
  }
  if (value['fixedNow'] !== undefined && Number.isNaN(Date.parse(value['fixedNow'] as string))) {
    errors.push(err(file, 'fixedNow', 'must be an ISO timestamp when present'));
  }
  if (errors.length > 0) return { ok: false, errors };
  return {
    ok: true,
    value: {
      calibrationId: value['calibrationId'] as string,
      datasetFile: value['datasetFile'] as string,
      outDir: value['outDir'] as string,
      targets: {
        minPrecision: targets['minPrecision'] as string,
        maxAbstention: maxAbstention as string,
        confidence: confidence as CalibrationTargets['confidence'],
        minAffirmedCases: minAffirmedCases as number,
        minBandCases: minBandCases as number,
      },
      ...(typeof value['fixedNow'] === 'string' ? { fixedNow: value['fixedNow'] as string } : {}),
    },
  };
}

export interface NoulMetrics {
  readonly cases: number;
  readonly threshold: number;
  readonly margin: number;
  readonly tp: number;
  readonly fp: number;
  readonly tn: number;
  readonly fn: number;
  readonly decided: number;
  readonly abstained: number;
  readonly precision: string | null;
  readonly recall: string | null;
  readonly precisionLowerBound: string | null;
  readonly coverage: string;
  readonly brier: string;
  readonly ece: string;
}

export interface ChoiceMetrics {
  readonly cases: number;
  readonly correct: number;
  readonly accuracy: string;
}

export interface NoulProposal {
  readonly threshold: number | null;
  readonly margin: number | null;
  readonly reason: string;
  readonly sampleSize: number;
  readonly affirmed: number;
}

export interface QuestionCalibration {
  readonly question: string;
  readonly kind: 'noul' | 'choice';
  readonly cases: number;
  readonly noul?: NoulMetrics;
  readonly choice?: ChoiceMetrics;
  readonly proposal?: NoulProposal;
}

export interface LanguageSlice {
  readonly language: string;
  readonly cases: number;
  readonly belowMinSlice: boolean;
  readonly noul: {
    readonly cases: number;
    readonly tp: number;
    readonly fp: number;
    readonly tn: number;
    readonly fn: number;
    readonly precision: string | null;
    readonly recall: string | null;
  };
  readonly choice: {
    readonly cases: number;
    readonly correct: number;
    readonly accuracy: string | null;
  };
}

export interface LatencySummary {
  readonly count: number;
  readonly p50Ms: number;
  readonly p95Ms: number;
  readonly p99Ms: number;
}

export interface CalibrationReport {
  readonly reportVersion: 'classifier-calibration.v1';
  readonly calibrationId: string;
  readonly generatedAt: string;
  readonly observationKind: ObservationKind;
  readonly status: 'fixture-provisional' | 'live-calibrated';
  readonly dataset: {
    readonly datasetVersion: string;
    readonly sha256: string;
    readonly provenance: string;
    readonly engine: string;
    readonly model: string;
    readonly projectorVersion: string;
    readonly rubricVersions: Readonly<Record<string, string>>;
  };
  readonly targets: CalibrationTargets;
  readonly totals: {
    readonly cases: number;
    readonly byQuestion: Readonly<Record<string, number>>;
    readonly byLanguage: Readonly<Record<string, number>>;
  };
  readonly questions: readonly QuestionCalibration[];
  readonly languages: readonly LanguageSlice[];
  readonly latency: {
    readonly overall: LatencySummary;
    readonly byLanguage: Readonly<Record<string, LatencySummary>>;
  };
  readonly unresolved: readonly { readonly question: string; readonly reason: string }[];
  readonly notes: string;
}

export interface ClassifierThresholdsArtifact {
  readonly artifactVersion: 'classifier-thresholds.v1';
  readonly calibrationId: string;
  readonly generatedAt: string;
  readonly status: 'fixture-provisional' | 'live-calibrated';
  readonly observationKind: ObservationKind;
  readonly datasetSha256: string;
  readonly binding: {
    readonly engine: string;
    readonly model: string;
    readonly projectorVersion: string;
    readonly rubricVersions: Readonly<Record<string, string>>;
  };
  readonly targets: CalibrationTargets;
  readonly noul: Readonly<
    Record<
      string,
      { readonly threshold: number; readonly margin: number; readonly sampleSize: number }
    >
  >;
  readonly unresolved: readonly { readonly question: string; readonly reason: string }[];
  readonly notes: string;
}

/** Nearest-rank percentile: index = ceil(p/100 × n) − 1 over ascending values. */
export function percentile(sortedAscending: readonly number[], p: number): number {
  if (sortedAscending.length === 0) return 0;
  const rank = Math.max(1, Math.ceil((p / 100) * sortedAscending.length));
  return sortedAscending[Math.min(rank, sortedAscending.length) - 1] as number;
}

/** Percentile summary over raw latencies. */
export function latencySummary(latencies: readonly number[]): LatencySummary {
  const sorted = [...latencies].sort((a, b) => a - b);
  return {
    count: sorted.length,
    p50Ms: percentile(sorted, 50),
    p95Ms: percentile(sorted, 95),
    p99Ms: percentile(sorted, 99),
  };
}

function noulCases(cases: readonly CalibrationCase[], question: string): NoulCalibrationCase[] {
  return cases.filter(
    (entry): entry is NoulCalibrationCase => entry.kind === 'noul' && entry.question === question,
  );
}

function choiceCases(cases: readonly CalibrationCase[], question: string): ChoiceCalibrationCase[] {
  return cases.filter(
    (entry): entry is ChoiceCalibrationCase =>
      entry.kind === 'choice' && entry.question === question,
  );
}

/** Metrics for one Noul question at a fixed threshold and margin. */
export function noulMetrics(
  cases: readonly NoulCalibrationCase[],
  threshold: number,
  margin: number,
  confidence: CalibrationTargets['confidence'],
): NoulMetrics {
  let tp = 0;
  let fp = 0;
  let tn = 0;
  let fn = 0;
  let decided = 0;
  let abstained = 0;
  let brierSum = 0;
  const bins = Array.from({ length: 10 }, () => ({ count: 0, probabilitySum: 0, positives: 0 }));
  for (const entry of cases) {
    if (Math.abs(entry.probability - threshold) < margin) abstained += 1;
    else decided += 1;
    const affirmed = entry.probability >= threshold;
    if (affirmed && entry.gold) tp += 1;
    else if (affirmed && !entry.gold) fp += 1;
    else if (!affirmed && entry.gold) fn += 1;
    else tn += 1;
    const target = entry.gold ? 1 : 0;
    brierSum += (entry.probability - target) ** 2;
    const bin = bins[Math.min(9, Math.floor(entry.probability * 10))];
    if (bin !== undefined) {
      bin.count += 1;
      bin.probabilitySum += entry.probability;
      bin.positives += target;
    }
  }
  const n = cases.length;
  let ece = 0;
  for (const bin of bins) {
    if (bin.count === 0) continue;
    const meanProbability = bin.probabilitySum / bin.count;
    const empirical = bin.positives / bin.count;
    ece += (bin.count / n) * Math.abs(empirical - meanProbability);
  }
  return {
    cases: n,
    threshold,
    margin,
    tp,
    fp,
    tn,
    fn,
    decided,
    abstained,
    precision: rate(tp, tp + fp),
    recall: rate(tp, tp + fn),
    precisionLowerBound:
      tp + fp === 0 ? null : wilsonLowerBound(tp, tp + fp, confidence).toFixed(4),
    coverage: rate(decided, n) ?? '0.0000',
    brier: (brierSum / n).toFixed(4),
    ece: ece.toFixed(4),
  };
}

/** Top-1 accuracy and mean entropy for one choice question. */
export function choiceMetrics(cases: readonly ChoiceCalibrationCase[]): ChoiceMetrics {
  let correct = 0;
  for (const entry of cases) {
    let best: { option: string; probability: number } | undefined;
    for (const option of entry.distribution) {
      if (best === undefined || option.probability > best.probability) best = option;
    }
    if (best?.option === entry.goldOption) correct += 1;
  }
  return {
    cases: cases.length,
    correct,
    accuracy: rate(correct, cases.length) ?? '0.0000',
  };
}

/**
 * Propose one Noul threshold and margin from observations.
 *
 * Threshold rule: the smallest grid value whose affirmed set meets
 *   (Wilson lower bound of precision ≥ target) ∧ (affirmed ≥ minAffirmedCases).
 * Margin rule: at that threshold, the smallest band width (≥ 0.01) whose
 * in-band set has at least minBandCases cases and a point-estimate precision
 * below the target — an observed unreliable zone worth abstaining on;
 * otherwise 0.00 with a recorded reason. A proposal is unresolved when no
 * threshold qualifies, or when the chosen threshold plus margin breaks the
 * abstention bound.
 */
export function proposeNoulThreshold(
  cases: readonly NoulCalibrationCase[],
  targets: CalibrationTargets,
): NoulProposal {
  const minPrecision = unit(targets.minPrecision);
  const maxAbstention = unit(targets.maxAbstention);
  const gridSteps = Math.round((THRESHOLD_MAX - THRESHOLD_MIN) / STEP);
  let chosen: { threshold: number; affirmed: number; lowerBound: number } | undefined;
  for (let step = 0; step <= gridSteps; step += 1) {
    const threshold = hundredths(THRESHOLD_MIN + step * STEP);
    const affirmed = cases.filter((entry) => entry.probability >= threshold);
    if (affirmed.length < targets.minAffirmedCases) continue;
    const correct = affirmed.filter((entry) => entry.gold).length;
    const lowerBound = wilsonLowerBound(correct, affirmed.length, targets.confidence);
    if (lowerBound >= minPrecision) {
      chosen = { threshold, affirmed: affirmed.length, lowerBound };
      break;
    }
  }
  if (chosen === undefined) {
    return {
      threshold: null,
      margin: null,
      reason: `no threshold in [${THRESHOLD_MIN},${THRESHOLD_MAX}] reaches precision lower bound ${targets.minPrecision} with at least ${targets.minAffirmedCases} affirmed cases`,
      sampleSize: cases.length,
      affirmed: 0,
    };
  }
  let margin = 0;
  let marginReason = 'no unreliable band observed; margin stays 0.00';
  const widthSteps = Math.round(MARGIN_MAX / STEP);
  for (let step = 1; step <= widthSteps; step += 1) {
    const width = hundredths(step * STEP);
    const band = cases.filter(
      (entry) => Math.abs(entry.probability - chosen.threshold) < width + EPSILON,
    );
    if (band.length < targets.minBandCases) continue;
    const bandCorrect = band.filter((entry) => entry.gold).length;
    if (bandCorrect / band.length < minPrecision) {
      margin = width;
      marginReason = `band ±${width.toFixed(2)} holds ${band.length} cases at ${rate(bandCorrect, band.length)} precision`;
      break;
    }
  }
  const metric = noulMetrics(cases, chosen.threshold, margin, targets.confidence);
  const abstainedShare = cases.length === 0 ? 0 : metric.abstained / cases.length;
  if (abstainedShare > maxAbstention) {
    return {
      threshold: null,
      margin: null,
      reason: `threshold ${chosen.threshold.toFixed(2)} with margin ${margin.toFixed(2)} abstains on ${(abstainedShare * 100).toFixed(1)}% of cases, above the ${targets.maxAbstention} bound`,
      sampleSize: cases.length,
      affirmed: chosen.affirmed,
    };
  }
  const decidedPrecision = metric.tp + metric.fp === 0 ? 1 : metric.tp / (metric.tp + metric.fp);
  if (metric.tp + metric.fp > 0 && decidedPrecision < minPrecision) {
    // Reachable when the margin left affirmed-but-mislabeled cases in the
    // decided zone: the enabled rule would not meet its own precision claim.
    return {
      threshold: null,
      margin: null,
      reason: `decided affirmed precision ${decidedPrecision.toFixed(4)} falls below ${targets.minPrecision} after abstention`,
      sampleSize: cases.length,
      affirmed: chosen.affirmed,
    };
  }
  return {
    threshold: Number(chosen.threshold.toFixed(2)),
    margin,
    reason: marginReason,
    sampleSize: cases.length,
    affirmed: chosen.affirmed,
  };
}

export interface CalibrationResult {
  readonly report: CalibrationReport;
  readonly thresholds: ClassifierThresholdsArtifact;
}

/**
 * Run one calibration: metrics, proposals, report, and versioned artifact.
 * Pure over the dataset; the caller owns file I/O.
 */
export function calibrate(args: {
  readonly calibrationId: string;
  readonly dataset: CalibrationDataset;
  readonly targets: CalibrationTargets;
  readonly datasetSha256: string;
  readonly generatedAt: string;
}): CalibrationResult {
  const { calibrationId, dataset, targets, datasetSha256, generatedAt } = args;
  const byQuestion = new Map<string, CalibrationCase[]>();
  const byLanguage = new Map<string, CalibrationCase[]>();
  for (const entry of dataset.cases) {
    const list = byQuestion.get(entry.question) ?? [];
    list.push(entry);
    byQuestion.set(entry.question, list);
    const langs = byLanguage.get(entry.language) ?? [];
    langs.push(entry);
    byLanguage.set(entry.language, langs);
  }

  const questions: QuestionCalibration[] = [];
  const unresolved: { question: string; reason: string }[] = [];
  const noulArtifact: Record<string, { threshold: number; margin: number; sampleSize: number }> =
    {};
  for (const question of [...byQuestion.keys()].sort()) {
    const all = byQuestion.get(question) ?? [];
    const nouls = noulCases(all, question);
    if (nouls.length > 0) {
      const proposal = proposeNoulThreshold(nouls, targets);
      const effectiveThreshold = proposal.threshold ?? THRESHOLD_MIN;
      const effectiveMargin = proposal.margin ?? 0;
      questions.push({
        question,
        kind: 'noul',
        cases: all.length,
        noul: noulMetrics(nouls, effectiveThreshold, effectiveMargin, targets.confidence),
        proposal,
      });
      if (proposal.threshold === null) {
        unresolved.push({ question, reason: proposal.reason });
      } else {
        noulArtifact[question] = {
          threshold: proposal.threshold,
          margin: proposal.margin ?? 0,
          sampleSize: nouls.length,
        };
      }
      continue;
    }
    const choices = choiceCases(all, question);
    questions.push({
      question,
      kind: 'choice',
      cases: all.length,
      choice: choiceMetrics(choices),
    });
  }

  const languages: LanguageSlice[] = [...byLanguage.keys()].sort().map((language) => {
    const all = byLanguage.get(language) ?? [];
    let tp = 0;
    let fp = 0;
    let tn = 0;
    let fn = 0;
    let noul = 0;
    for (const entry of all) {
      if (entry.kind !== 'noul') continue;
      noul += 1;
      // Pooled slice check at each question's proposed threshold (falls back
      // to the grid minimum when unresolved) with no band.
      const proposal = questions.find((row) => row.question === entry.question)?.proposal;
      const threshold = proposal?.threshold ?? THRESHOLD_MIN;
      const affirmed = entry.probability >= threshold;
      if (affirmed && entry.gold) tp += 1;
      else if (affirmed && !entry.gold) fp += 1;
      else if (!affirmed && entry.gold) fn += 1;
      else tn += 1;
    }
    const choices = all.filter((entry): entry is ChoiceCalibrationCase => entry.kind === 'choice');
    const correct = choiceMetrics(choices).correct;
    return {
      language,
      cases: all.length,
      belowMinSlice: all.length < MIN_SLICE_CASES,
      noul: {
        cases: noul,
        tp,
        fp,
        tn,
        fn,
        precision: rate(tp, tp + fp),
        recall: rate(tp, tp + fn),
      },
      choice: {
        cases: choices.length,
        correct,
        accuracy: rate(correct, choices.length),
      },
    };
  });

  const allLatencies = dataset.cases.map((entry) => entry.latencyMs);
  const latencyByLanguage: Record<string, LatencySummary> = {};
  for (const language of [...byLanguage.keys()].sort()) {
    latencyByLanguage[language] = latencySummary(
      (byLanguage.get(language) ?? []).map((entry) => entry.latencyMs),
    );
  }

  const status: CalibrationReport['status'] =
    dataset.observationKind === 'recorded-live' ? 'live-calibrated' : 'fixture-provisional';
  const notes =
    status === 'fixture-provisional'
      ? 'Fixture-derived calibration. Thresholds are provisional and must not be represented as live classifier accuracy; run the credentialed live calibration before enabling them in production.'
      : 'Live-observed calibration from recorded classifier traffic.';
  const report: CalibrationReport = {
    reportVersion: 'classifier-calibration.v1',
    calibrationId,
    generatedAt,
    observationKind: dataset.observationKind,
    status,
    dataset: {
      datasetVersion: dataset.datasetVersion,
      sha256: datasetSha256,
      provenance: dataset.provenance,
      engine: dataset.engine,
      model: dataset.model,
      projectorVersion: dataset.projectorVersion,
      rubricVersions: dataset.rubricVersions,
    },
    targets,
    totals: {
      cases: dataset.cases.length,
      byQuestion: Object.fromEntries(
        [...byQuestion.entries()].sort().map(([key, list]) => [key, list.length]),
      ),
      byLanguage: Object.fromEntries(
        [...byLanguage.entries()].sort().map(([key, list]) => [key, list.length]),
      ),
    },
    questions,
    languages,
    latency: { overall: latencySummary(allLatencies), byLanguage: latencyByLanguage },
    unresolved,
    notes,
  };
  const thresholds: ClassifierThresholdsArtifact = {
    artifactVersion: 'classifier-thresholds.v1',
    calibrationId,
    generatedAt,
    status,
    observationKind: dataset.observationKind,
    datasetSha256,
    binding: {
      engine: dataset.engine,
      model: dataset.model,
      projectorVersion: dataset.projectorVersion,
      rubricVersions: dataset.rubricVersions,
    },
    targets,
    noul: noulArtifact,
    unresolved,
    notes,
  };
  return { report, thresholds };
}

export interface ThresholdsBinding {
  readonly engine: string;
  readonly model: string;
  readonly projectorVersion: string;
  readonly rubricVersions: Readonly<Record<string, string>>;
}

/**
 * Compare a thresholds artifact against the currently wired interpretation
 * revisions. Any mismatch makes the artifact stale: recalibrate before use.
 */
export function validateThresholdsArtifact(
  artifact: ClassifierThresholdsArtifact,
  current: ThresholdsBinding,
): { ok: true } | { ok: false; stale: string[] } {
  const stale: string[] = [];
  if (artifact.binding.engine !== current.engine) {
    stale.push(`engine changed: artifact ${artifact.binding.engine}, current ${current.engine}`);
  }
  if (artifact.binding.model !== current.model) {
    stale.push(`model changed: artifact ${artifact.binding.model}, current ${current.model}`);
  }
  if (artifact.binding.projectorVersion !== current.projectorVersion) {
    stale.push(
      `projector changed: artifact ${artifact.binding.projectorVersion}, current ${current.projectorVersion}`,
    );
  }
  const names = new Set([
    ...Object.keys(artifact.binding.rubricVersions),
    ...Object.keys(current.rubricVersions),
  ]);
  for (const name of [...names].sort()) {
    const artifactVersion = artifact.binding.rubricVersions[name];
    const currentVersion = current.rubricVersions[name];
    if (artifactVersion !== currentVersion) {
      stale.push(
        `rubric ${name} changed: artifact ${artifactVersion ?? 'absent'}, current ${currentVersion ?? 'absent'}`,
      );
    }
  }
  return stale.length === 0 ? { ok: true } : { ok: false, stale };
}

/** Markdown companion for a calibration report. */
export function renderCalibrationMarkdown(report: CalibrationReport): string {
  const lines: string[] = [];
  lines.push(`# Classifier calibration ${report.calibrationId}`);
  lines.push('');
  lines.push(
    `- Status: **${report.status}** (${report.observationKind}); generated at ${report.generatedAt}.`,
  );
  lines.push(
    `- Dataset: ${report.dataset.datasetVersion} (sha256 ${report.dataset.sha256.slice(0, 16)}…), engine ${report.dataset.engine}, model ${report.dataset.model}, projector ${report.dataset.projectorVersion}.`,
  );
  lines.push(`- ${report.notes}`);
  lines.push(
    `- Cases: ${report.totals.cases} across ${Object.keys(report.totals.byQuestion).length} questions and ${Object.keys(report.totals.byLanguage).length} language slices.`,
  );
  lines.push('');
  lines.push('## Thresholds');
  lines.push('');
  lines.push(
    '| Question | Kind | Cases | Threshold | Margin | Precision (lower bound) | Recall | Coverage | Brier | ECE |',
  );
  lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |');
  for (const row of report.questions) {
    if (row.noul !== undefined) {
      const proposal = row.proposal;
      lines.push(
        `| ${row.question} | noul | ${row.cases} | ${proposal?.threshold ?? 'unresolved'} | ${proposal?.margin ?? '—'} | ${row.noul.precision ?? '—'} (${row.noul.precisionLowerBound ?? '—'}) | ${row.noul.recall ?? '—'} | ${row.noul.coverage} | ${row.noul.brier} | ${row.noul.ece} |`,
      );
    } else if (row.choice !== undefined) {
      lines.push(
        `| ${row.question} | choice | ${row.cases} | — | — | accuracy ${row.choice.accuracy} | — | — | — | — |`,
      );
    }
  }
  lines.push('');
  if (report.unresolved.length > 0) {
    lines.push('## Unresolved questions (no threshold enabled)');
    lines.push('');
    lines.push(
      'Metrics for unresolved questions are shown at the grid minimum for reference only; no threshold is enabled.',
    );
    lines.push('');
    for (const entry of report.unresolved) lines.push(`- **${entry.question}**: ${entry.reason}`);
    lines.push('');
  }
  lines.push('## Latency by language (ms)');
  lines.push('');
  lines.push('| Language | Cases | p50 | p95 | p99 | Below min slice |');
  lines.push('| --- | --- | --- | --- | --- | --- |');
  for (const slice of report.languages) {
    const summary = report.latency.byLanguage[slice.language];
    lines.push(
      `| ${slice.language} | ${slice.cases} | ${summary?.p50Ms ?? '—'} | ${summary?.p95Ms ?? '—'} | ${summary?.p99Ms ?? '—'} | ${slice.belowMinSlice ? 'yes' : 'no'} |`,
    );
  }
  const overall = report.latency.overall;
  lines.push('');
  lines.push(
    `Overall latency: p50 ${overall.p50Ms}ms, p95 ${overall.p95Ms}ms, p99 ${overall.p99Ms}ms over ${overall.count} cases.`,
  );
  lines.push('');
  return lines.join('\n');
}

/** Canonical JSON for a calibration report. */
export function renderCalibrationJson(report: CalibrationReport): string {
  return canonicalJson(report);
}

/** Canonical JSON for a thresholds artifact. */
export function renderThresholdsJson(artifact: ClassifierThresholdsArtifact): string {
  return canonicalJson(artifact);
}

/** SHA-256 of the dataset file bytes, recorded in report and artifact. */
export function datasetSha256(bytes: Buffer | string): string {
  return createHash('sha256').update(bytes).digest('hex');
}

/** Read and validate the dataset a config names. */
export function loadCalibrationDataset(
  config: CalibrationConfig,
  configDir: string,
):
  | { ok: true; value: CalibrationDataset; sha256: string; raw: string }
  | { ok: false; errors: ConfigError[] } {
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
  const validated = validateCalibrationDataset(parsed, datasetPath);
  if (!validated.ok) return validated;
  return { ok: true, value: validated.value, sha256: datasetSha256(raw), raw };
}
