// Launch-gate specification and mechanical evaluator (T045). The checked-in
// gate file carries every required value (no unset fields, no hidden
// defaults); the evaluator turns one measurement into per-gate verdicts, an
// overall verdict, and an explicit statement of whether production claims are
// blocked. Failure or insufficient power blocks claims, never development.
//
// Value provenance: decision answers L1-L12 delegate numerical thresholds to
// implementation/evaluation work, and H2 requires a per-profile margin set
// before launch. The committed values are grounded, provisional targets
// derived from the fixture evidence available before any live run (replay cost
// ratios, ablation recall invariants, the standing reliability floor, and the
// classifier working budget), with the derivation recorded per gate and a
// recalibration rule that binds them to the pre-registered held-out run.
// The gate confidence is one-sided and applies to the interval, the decision,
// and the sample-size alpha alike.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { compareDecimals, parseDecimalToNanos } from '@heimdall/contracts';
import { canonicalJson } from './report.js';
import type { ConfigError } from './config.js';

export type GateStatus = 'pass' | 'fail' | 'insufficient-power' | 'insufficient-evidence';

export interface QualityGate {
  readonly metric: 'task-success-rate';
  readonly nonInferiorityMargin: string;
  readonly confidence: '0.90' | '0.95' | '0.99';
  readonly intervalMethod: 'paired-wald-difference';
  readonly discordanceAssumption: string;
  readonly power: '0.80' | '0.90' | '0.95';
  readonly minPairedTasks: number;
  readonly derivation: string;
}

export interface CostGate {
  readonly metric: 'cost-per-successful-task';
  readonly maxRatioVsBaseline: string;
  readonly derivation: string;
}

export interface LatencyGate {
  readonly metric: 'router-p95-ms-excluding-provider';
  readonly maxMs: number;
  readonly derivation: string;
}

export interface ReliabilityGate {
  readonly metric: 'attempt-success-rate';
  readonly minLowerBound: string;
  readonly minAttempts: number;
  readonly derivation: string;
}

export interface ToolRecallGate {
  readonly metric: 'essential-tool-recall';
  readonly minRecall: string;
  readonly minTasks: number;
  readonly derivation: string;
}

export interface NoRouteGate {
  readonly metric: 'no-route-rate';
  readonly maxRate: string;
  readonly minTasks: number;
  readonly derivation: string;
}

export interface StoppingRule {
  readonly maxSpendUsd: string;
  readonly stopOnQualityFailure: boolean;
  readonly description: string;
}

export interface ProfileGates {
  readonly baseline: { readonly kind: 'strongest-eligible'; readonly description: string };
  readonly quality: QualityGate;
  readonly cost: CostGate;
  readonly latency: LatencyGate;
  readonly reliability: ReliabilityGate;
  readonly toolRecall: ToolRecallGate;
  readonly noRoute: NoRouteGate;
  readonly stoppingRule: StoppingRule;
}

export interface GateFile {
  readonly gateVersion: 'launch-gates.v1';
  readonly status: 'provisional-fixture' | 'live-calibrated';
  readonly createdAt: string;
  readonly recalibrationRule: string;
  readonly profiles: Readonly<Record<string, ProfileGates>>;
}

export interface GateMeasurement {
  readonly measurementVersion: 'gate-measurement.v1';
  readonly runId: string;
  readonly profile: string;
  readonly baselineKind: string;
  readonly pairedTasks: number;
  readonly quality: {
    readonly baselineOnlySuccesses: number;
    readonly candidateOnlySuccesses: number;
  };
  readonly cost: {
    readonly currency: string;
    readonly baselineCostPerSuccess: string;
    readonly candidateCostPerSuccess: string;
  };
  readonly latency: { readonly routerP95Ms: number | null };
  readonly reliability: { readonly attempts: number; readonly successes: number };
  readonly toolRecall: {
    readonly tasks: number;
    readonly essentialVisible: number;
    readonly essentialTotal: number;
  };
  readonly noRoute: { readonly tasks: number; readonly noRoute: number };
  readonly spend: { readonly currency: string; readonly total: string };
  readonly notes: string;
}

export interface GateResult {
  readonly gate: 'quality' | 'cost' | 'latency' | 'reliability' | 'toolRecall' | 'noRoute';
  readonly status: GateStatus;
  readonly observed: string;
  readonly requirement: string;
  readonly method: string;
  readonly reasons: readonly string[];
}

export interface GateReport {
  readonly reportVersion: 'launch-gate-report.v1';
  readonly gateVersion: GateFile['gateVersion'];
  readonly gateStatus: GateFile['status'];
  readonly runId: string;
  readonly profile: string;
  readonly baselineKind: string;
  readonly generatedAt: string;
  readonly gates: readonly GateResult[];
  readonly overall: {
    readonly status: GateStatus;
    readonly productionClaimBlocked: boolean;
    readonly statement: string;
  };
  readonly stopping: {
    readonly evaluated: boolean;
    readonly stop: boolean;
    readonly reasons: readonly string[];
  };
  readonly derivationNotes: readonly string[];
}

export interface GatesConfigFile {
  readonly gateFile: string;
  readonly measurementFile: string;
  readonly outDir: string;
  readonly reportBaseName: string;
  readonly fixedNow?: string;
}

const Z_VALUES: Readonly<Record<QualityGate['confidence'], number>> = {
  // One-sided z values: the gate confidence is one-sided for the interval,
  // the non-inferiority decision, and the sample-size alpha.
  '0.90': 1.2815515655446004,
  '0.95': 1.6448536269514722,
  '0.99': 2.3263478740408408,
};

/** Fixed power z values; the gate file declares one of these, never an interpolation. */
const POWER_Z_VALUES: Readonly<Record<QualityGate['power'], number>> = {
  '0.80': 0.8416212335729143,
  '0.90': 1.2815515655446004,
  '0.95': 1.6448536269514722,
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function err(file: string, field: string, reason: string): ConfigError {
  return { file, field, reason };
}

function decimal(value: unknown): boolean {
  return typeof value === 'string' && /^(0(\.\d{1,9})?|1(\.0{1,9})?)$/.test(value);
}

function nonNegativeDecimal(value: unknown): boolean {
  return typeof value === 'string' && /^\d{1,18}(\.\d{1,9})?$/.test(value);
}

function positiveInt(value: unknown): boolean {
  return Number.isInteger(value) && (value as number) >= 1;
}

function requireString(errors: ConfigError[], file: string, field: string, value: unknown): void {
  if (typeof value !== 'string' || (value as string).length === 0) {
    errors.push(err(file, field, 'must be a non-empty string'));
  }
}

function validateProfileGates(
  errors: ConfigError[],
  file: string,
  prefix: string,
  value: unknown,
): void {
  if (!isRecord(value)) {
    errors.push(err(file, prefix, 'must be an object'));
    return;
  }
  const baseline = value['baseline'];
  if (!isRecord(baseline) || baseline['kind'] !== 'strongest-eligible') {
    errors.push(err(file, `${prefix}.baseline`, "must declare kind 'strongest-eligible'"));
  } else {
    requireString(errors, file, `${prefix}.baseline.description`, baseline['description']);
  }
  const quality = value['quality'];
  if (!isRecord(quality)) {
    errors.push(err(file, `${prefix}.quality`, 'must be an object'));
  } else {
    if (quality['metric'] !== 'task-success-rate') {
      errors.push(err(file, `${prefix}.quality.metric`, "must be 'task-success-rate'"));
    }
    if (!decimal(quality['nonInferiorityMargin'])) {
      errors.push(
        err(file, `${prefix}.quality.nonInferiorityMargin`, 'must be a decimal string in [0,1]'),
      );
    }
    if (
      quality['confidence'] !== '0.90' &&
      quality['confidence'] !== '0.95' &&
      quality['confidence'] !== '0.99'
    ) {
      errors.push(err(file, `${prefix}.quality.confidence`, "must be '0.90', '0.95', or '0.99'"));
    }
    if (quality['intervalMethod'] !== 'paired-wald-difference') {
      errors.push(
        err(file, `${prefix}.quality.intervalMethod`, "must be 'paired-wald-difference'"),
      );
    }
    if (!decimal(quality['discordanceAssumption'])) {
      errors.push(
        err(file, `${prefix}.quality.discordanceAssumption`, 'must be a decimal string in [0,1]'),
      );
    }
    if (quality['power'] !== '0.80' && quality['power'] !== '0.90' && quality['power'] !== '0.95') {
      errors.push(
        err(file, `${prefix}.quality.power`, "must be '0.80', '0.90', or '0.95' (fixed z values)"),
      );
    }
    if (!positiveInt(quality['minPairedTasks'])) {
      errors.push(err(file, `${prefix}.quality.minPairedTasks`, 'must be a positive integer'));
    }
    requireString(errors, file, `${prefix}.quality.derivation`, quality['derivation']);
  }
  const cost = value['cost'];
  if (!isRecord(cost)) {
    errors.push(err(file, `${prefix}.cost`, 'must be an object'));
  } else {
    if (cost['metric'] !== 'cost-per-successful-task') {
      errors.push(err(file, `${prefix}.cost.metric`, "must be 'cost-per-successful-task'"));
    }
    if (!nonNegativeDecimal(cost['maxRatioVsBaseline'])) {
      errors.push(err(file, `${prefix}.cost.maxRatioVsBaseline`, 'must be a decimal string'));
    }
    requireString(errors, file, `${prefix}.cost.derivation`, cost['derivation']);
  }
  const latency = value['latency'];
  if (!isRecord(latency)) {
    errors.push(err(file, `${prefix}.latency`, 'must be an object'));
  } else {
    if (latency['metric'] !== 'router-p95-ms-excluding-provider') {
      errors.push(
        err(file, `${prefix}.latency.metric`, "must be 'router-p95-ms-excluding-provider'"),
      );
    }
    if (!positiveInt(latency['maxMs'])) {
      errors.push(err(file, `${prefix}.latency.maxMs`, 'must be a positive integer'));
    }
    requireString(errors, file, `${prefix}.latency.derivation`, latency['derivation']);
  }
  const reliability = value['reliability'];
  if (!isRecord(reliability)) {
    errors.push(err(file, `${prefix}.reliability`, 'must be an object'));
  } else {
    if (reliability['metric'] !== 'attempt-success-rate') {
      errors.push(err(file, `${prefix}.reliability.metric`, "must be 'attempt-success-rate'"));
    }
    if (!decimal(reliability['minLowerBound'])) {
      errors.push(
        err(file, `${prefix}.reliability.minLowerBound`, 'must be a decimal string in [0,1]'),
      );
    }
    if (!positiveInt(reliability['minAttempts'])) {
      errors.push(err(file, `${prefix}.reliability.minAttempts`, 'must be a positive integer'));
    }
    requireString(errors, file, `${prefix}.reliability.derivation`, reliability['derivation']);
  }
  const toolRecall = value['toolRecall'];
  if (!isRecord(toolRecall)) {
    errors.push(err(file, `${prefix}.toolRecall`, 'must be an object'));
  } else {
    if (toolRecall['metric'] !== 'essential-tool-recall') {
      errors.push(err(file, `${prefix}.toolRecall.metric`, "must be 'essential-tool-recall'"));
    }
    if (!decimal(toolRecall['minRecall'])) {
      errors.push(err(file, `${prefix}.toolRecall.minRecall`, 'must be a decimal string in [0,1]'));
    }
    if (!positiveInt(toolRecall['minTasks'])) {
      errors.push(err(file, `${prefix}.toolRecall.minTasks`, 'must be a positive integer'));
    }
    requireString(errors, file, `${prefix}.toolRecall.derivation`, toolRecall['derivation']);
  }
  const noRoute = value['noRoute'];
  if (!isRecord(noRoute)) {
    errors.push(err(file, `${prefix}.noRoute`, 'must be an object'));
  } else {
    if (noRoute['metric'] !== 'no-route-rate') {
      errors.push(err(file, `${prefix}.noRoute.metric`, "must be 'no-route-rate'"));
    }
    if (!decimal(noRoute['maxRate'])) {
      errors.push(err(file, `${prefix}.noRoute.maxRate`, 'must be a decimal string in [0,1]'));
    }
    if (!positiveInt(noRoute['minTasks'])) {
      errors.push(err(file, `${prefix}.noRoute.minTasks`, 'must be a positive integer'));
    }
    requireString(errors, file, `${prefix}.noRoute.derivation`, noRoute['derivation']);
  }
  const stopping = value['stoppingRule'];
  if (!isRecord(stopping)) {
    errors.push(err(file, `${prefix}.stoppingRule`, 'must be an object'));
  } else {
    if (!nonNegativeDecimal(stopping['maxSpendUsd'])) {
      errors.push(err(file, `${prefix}.stoppingRule.maxSpendUsd`, 'must be a decimal string'));
    }
    if (typeof stopping['stopOnQualityFailure'] !== 'boolean') {
      errors.push(err(file, `${prefix}.stoppingRule.stopOnQualityFailure`, 'must be a boolean'));
    }
    requireString(errors, file, `${prefix}.stoppingRule.description`, stopping['description']);
  }
}

/** Validate a gate file. Every required value must be present; no defaults exist. */
export function validateGateFile(
  value: unknown,
  file: string,
): { ok: true; value: GateFile } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value))
    return { ok: false, errors: [err(file, '$', 'gate file must be an object')] };
  if (value['gateVersion'] !== 'launch-gates.v1') {
    errors.push(err(file, 'gateVersion', 'must be launch-gates.v1'));
  }
  if (value['status'] !== 'provisional-fixture' && value['status'] !== 'live-calibrated') {
    errors.push(err(file, 'status', "must be 'provisional-fixture' or 'live-calibrated'"));
  }
  if (
    typeof value['createdAt'] !== 'string' ||
    Number.isNaN(Date.parse(value['createdAt'] as string))
  ) {
    errors.push(err(file, 'createdAt', 'must be an ISO timestamp'));
  }
  requireString(errors, file, 'recalibrationRule', value['recalibrationRule']);
  const profiles = value['profiles'];
  if (!isRecord(profiles) || Object.keys(profiles).length === 0) {
    errors.push(err(file, 'profiles', 'must define at least one profile'));
  } else {
    for (const [profile, gates] of Object.entries(profiles)) {
      validateProfileGates(errors, file, `profiles.${profile}`, gates);
    }
  }
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: value as unknown as GateFile };
}

/** Validate one gate measurement. */
export function validateGateMeasurement(
  value: unknown,
  file: string,
): { ok: true; value: GateMeasurement } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value))
    return { ok: false, errors: [err(file, '$', 'measurement must be an object')] };
  if (value['measurementVersion'] !== 'gate-measurement.v1') {
    errors.push(err(file, 'measurementVersion', 'must be gate-measurement.v1'));
  }
  for (const field of ['runId', 'profile', 'baselineKind', 'notes']) {
    requireString(errors, file, field, value[field]);
  }
  if (!positiveInt(value['pairedTasks'])) {
    errors.push(err(file, 'pairedTasks', 'must be a positive integer'));
  }
  const quality = value['quality'];
  if (
    !isRecord(quality) ||
    !Number.isInteger(quality['baselineOnlySuccesses']) ||
    !Number.isInteger(quality['candidateOnlySuccesses'])
  ) {
    errors.push(
      err(file, 'quality', 'must carry integer baselineOnlySuccesses and candidateOnlySuccesses'),
    );
  } else {
    const b = quality['baselineOnlySuccesses'] as number;
    const c = quality['candidateOnlySuccesses'] as number;
    if (b < 0 || c < 0) errors.push(err(file, 'quality', 'discordant counts must be non-negative'));
    if (Number.isInteger(value['pairedTasks']) && b + c > (value['pairedTasks'] as number)) {
      errors.push(err(file, 'quality', 'discordant counts cannot exceed pairedTasks'));
    }
  }
  const cost = value['cost'];
  if (
    !isRecord(cost) ||
    typeof cost['currency'] !== 'string' ||
    (cost['currency'] as string).length !== 3 ||
    !nonNegativeDecimal(cost['baselineCostPerSuccess']) ||
    !nonNegativeDecimal(cost['candidateCostPerSuccess'])
  ) {
    errors.push(err(file, 'cost', 'must carry a currency and non-negative decimal costs'));
  }
  const latency = value['latency'];
  if (
    !isRecord(latency) ||
    (latency['routerP95Ms'] !== null && typeof latency['routerP95Ms'] !== 'number')
  ) {
    errors.push(err(file, 'latency', 'must carry routerP95Ms as a number or null'));
  }
  const reliability = value['reliability'];
  if (
    !isRecord(reliability) ||
    !Number.isInteger(reliability['attempts']) ||
    !Number.isInteger(reliability['successes']) ||
    (reliability['successes'] as number) > (reliability['attempts'] as number) ||
    (reliability['attempts'] as number) < 0 ||
    (reliability['successes'] as number) < 0
  ) {
    errors.push(
      err(
        file,
        'reliability',
        'must carry non-negative attempts and successes with successes <= attempts',
      ),
    );
  }
  const toolRecall = value['toolRecall'];
  if (
    !isRecord(toolRecall) ||
    !Number.isInteger(toolRecall['tasks']) ||
    !Number.isInteger(toolRecall['essentialVisible']) ||
    !Number.isInteger(toolRecall['essentialTotal']) ||
    (toolRecall['essentialVisible'] as number) > (toolRecall['essentialTotal'] as number) ||
    (toolRecall['essentialTotal'] as number) < 0
  ) {
    errors.push(
      err(
        file,
        'toolRecall',
        'must carry non-negative counts with essentialVisible <= essentialTotal',
      ),
    );
  }
  const noRoute = value['noRoute'];
  if (
    !isRecord(noRoute) ||
    !Number.isInteger(noRoute['tasks']) ||
    !Number.isInteger(noRoute['noRoute']) ||
    (noRoute['noRoute'] as number) > (noRoute['tasks'] as number) ||
    (noRoute['tasks'] as number) < 0
  ) {
    errors.push(err(file, 'noRoute', 'must carry non-negative counts with noRoute <= tasks'));
  }
  const spend = value['spend'];
  if (
    !isRecord(spend) ||
    typeof spend['currency'] !== 'string' ||
    !nonNegativeDecimal(spend['total'])
  ) {
    errors.push(err(file, 'spend', 'must carry a currency and a non-negative decimal total'));
  }
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: value as unknown as GateMeasurement };
}

/** z for a one-sided interval confidence. */
function zFor(confidence: QualityGate['confidence']): number {
  return Z_VALUES[confidence];
}

/**
 * One-sided Wilson score lower bound at the gate confidence. Kept local so the
 * gate's one-sided interpretation is explicit and does not silently reuse a
 * two-sided interval from elsewhere.
 */
export function wilsonLowerBoundOneSided(
  successes: number,
  total: number,
  confidence: QualityGate['confidence'],
): number {
  if (total <= 0) return 0;
  const z = zFor(confidence);
  const p = successes / total;
  const z2 = z * z;
  const denominator = 1 + z2 / total;
  const center = p + z2 / (2 * total);
  const spread = z * Math.sqrt((p * (1 - p) + z2 / (4 * total)) / total);
  return (center - spread) / denominator;
}

/**
 * Paired Wald interval lower bound for the success-rate difference, using the
 * discordant-pair variance: d = (c - b) / n, Var = (p01 + p10 - (p10 - p01)^2) / n.
 * Transparent and reproducible; reported to six decimal places.
 */
export function pairedDifferenceLowerBound(
  baselineOnlySuccesses: number,
  candidateOnlySuccesses: number,
  pairedTasks: number,
  confidence: QualityGate['confidence'],
): string {
  if (pairedTasks <= 0) return '0.000000';
  const b = baselineOnlySuccesses;
  const c = candidateOnlySuccesses;
  const n = pairedTasks;
  const difference = (c - b) / n;
  const p01 = b / n;
  const p10 = c / n;
  const variance = (p01 + p10 - (p10 - p01) ** 2) / n;
  const lower = difference - zFor(confidence) * Math.sqrt(Math.max(0, variance));
  return lower.toFixed(6);
}

/**
 * Required paired tasks for a non-inferiority margin at the given discordance
 * assumption and power: ceil((z_1-alpha + z_power)^2 * pDiscordant / margin^2).
 * The gate file records the inputs and the computed value; a run that observes
 * a different discordance recalibrates the requirement. Power uses the same
 * fixed-z approach as confidence: no interpolation.
 */
export function sampleSizeForPairedDifference(args: {
  readonly margin: string;
  readonly discordanceAssumption: string;
  readonly confidence: QualityGate['confidence'];
  readonly power: QualityGate['power'];
}): number {
  const margin = Number(args.margin);
  const discordance = Number(args.discordanceAssumption);
  const zPower = POWER_Z_VALUES[args.power];
  if (!(margin > 0) || !(discordance > 0) || zPower === undefined) return 0;
  const zAlpha = zFor(args.confidence);
  return Math.ceil(((zAlpha + zPower) ** 2 * discordance) / margin ** 2);
}

/** Evaluate one measurement against the profile's gates. Deterministic and mechanical. */
export function evaluateGates(args: {
  readonly gateFile: GateFile;
  readonly measurement: GateMeasurement;
  readonly generatedAt: string;
}): GateReport {
  const { gateFile, measurement, generatedAt } = args;
  const profile = gateFile.profiles[measurement.profile];
  if (profile === undefined) {
    throw new Error(
      `gate file has no profile ${JSON.stringify(measurement.profile)} (defined: ${Object.keys(gateFile.profiles).join(', ')})`,
    );
  }
  if (measurement.baselineKind !== profile.baseline.kind) {
    throw new Error(
      `measurement baseline ${JSON.stringify(measurement.baselineKind)} does not match the gate baseline ${JSON.stringify(profile.baseline.kind)}`,
    );
  }
  const confidence = profile.quality.confidence;
  const gates: GateResult[] = [];

  // Quality: paired difference lower bound against the negative margin.
  {
    const margin = Number(profile.quality.nonInferiorityMargin);
    const lower = pairedDifferenceLowerBound(
      measurement.quality.baselineOnlySuccesses,
      measurement.quality.candidateOnlySuccesses,
      measurement.pairedTasks,
      confidence,
    );
    const reasons: string[] = [];
    let status: GateStatus;
    if (measurement.pairedTasks < profile.quality.minPairedTasks) {
      status = 'insufficient-power';
      reasons.push(
        `paired tasks ${measurement.pairedTasks} below the pre-registered requirement ${profile.quality.minPairedTasks}`,
      );
    } else if (Number(lower) >= -margin) {
      status = 'pass';
      reasons.push(
        `lower bound ${lower} is within the tolerated regression -${profile.quality.nonInferiorityMargin}`,
      );
    } else {
      status = 'fail';
      reasons.push(
        `lower bound ${lower} exceeds the tolerated regression -${profile.quality.nonInferiorityMargin}`,
      );
    }
    gates.push({
      gate: 'quality',
      status,
      observed: `lower bound ${lower} (baseline-only ${measurement.quality.baselineOnlySuccesses}, candidate-only ${measurement.quality.candidateOnlySuccesses}, n=${measurement.pairedTasks})`,
      requirement: `paired difference lower bound >= -${profile.quality.nonInferiorityMargin} at ${confidence}`,
      method: profile.quality.intervalMethod,
      reasons,
    });
  }

  // Cost: ratio of cost per successful task against the cap.
  {
    const baseline = Number(measurement.cost.baselineCostPerSuccess);
    const candidate = Number(measurement.cost.candidateCostPerSuccess);
    const reasons: string[] = [];
    let status: GateStatus;
    let observed: string;
    if (!(baseline > 0)) {
      status = 'insufficient-evidence';
      observed = `baseline cost ${measurement.cost.baselineCostPerSuccess} ${measurement.cost.currency} is not usable`;
      reasons.push('baseline cost per successful task must be positive to form a ratio');
    } else {
      const ratio = (candidate / baseline).toFixed(6);
      observed = `ratio ${ratio} (${measurement.cost.candidateCostPerSuccess} / ${measurement.cost.baselineCostPerSuccess} ${measurement.cost.currency})`;
      if (Number(ratio) <= Number(profile.cost.maxRatioVsBaseline)) {
        status = 'pass';
        reasons.push(`ratio ${ratio} is at or below ${profile.cost.maxRatioVsBaseline}`);
      } else {
        status = 'fail';
        reasons.push(`ratio ${ratio} exceeds ${profile.cost.maxRatioVsBaseline}`);
      }
    }
    gates.push({
      gate: 'cost',
      status,
      observed,
      requirement: `cost per successful task <= ${profile.cost.maxRatioVsBaseline} x baseline`,
      method: 'exact decimal ratio',
      reasons,
    });
  }

  // Latency: router p95 excluding provider time.
  {
    const observedMs = measurement.latency.routerP95Ms;
    const reasons: string[] = [];
    let status: GateStatus;
    if (observedMs === null) {
      status = 'insufficient-evidence';
      reasons.push('router p95 was not measured in this run');
    } else if (observedMs <= profile.latency.maxMs) {
      status = 'pass';
      reasons.push(`router p95 ${observedMs} ms is within ${profile.latency.maxMs} ms`);
    } else {
      status = 'fail';
      reasons.push(`router p95 ${observedMs} ms exceeds ${profile.latency.maxMs} ms`);
    }
    gates.push({
      gate: 'latency',
      status,
      observed: observedMs === null ? 'not measured' : `${observedMs} ms`,
      requirement: `router p95 <= ${profile.latency.maxMs} ms excluding provider time`,
      method: 'measured percentile',
      reasons,
    });
  }

  // Reliability: Wilson lower bound of attempt success rate.
  {
    const { attempts, successes } = measurement.reliability;
    const reasons: string[] = [];
    let status: GateStatus;
    let observed: string;
    if (attempts < profile.reliability.minAttempts) {
      status = 'insufficient-power';
      observed = `${successes}/${attempts} attempts`;
      reasons.push(`attempts ${attempts} below the required ${profile.reliability.minAttempts}`);
    } else {
      const lower = wilsonLowerBoundOneSided(successes, attempts, confidence).toFixed(6);
      observed = `lower bound ${lower} (${successes}/${attempts})`;
      if (Number(lower) >= Number(profile.reliability.minLowerBound)) {
        status = 'pass';
        reasons.push(`lower bound ${lower} meets ${profile.reliability.minLowerBound}`);
      } else {
        status = 'fail';
        reasons.push(`lower bound ${lower} is below ${profile.reliability.minLowerBound}`);
      }
    }
    gates.push({
      gate: 'reliability',
      status,
      observed,
      requirement: `attempt success rate lower bound >= ${profile.reliability.minLowerBound} at ${confidence}`,
      method: 'wilson-lower-bound',
      reasons,
    });
  }

  // Tool recall: essential tools visible across measured tasks.
  {
    const { tasks, essentialVisible, essentialTotal } = measurement.toolRecall;
    const reasons: string[] = [];
    let status: GateStatus;
    let observed: string;
    if (essentialTotal === 0) {
      status = 'insufficient-evidence';
      observed = 'no essential tools recorded';
      reasons.push('essential tool recall needs at least one essential tool in the measured tasks');
    } else if (tasks < profile.toolRecall.minTasks) {
      status = 'insufficient-power';
      observed = `${essentialVisible}/${essentialTotal} across ${tasks} tasks`;
      reasons.push(`tasks ${tasks} below the required ${profile.toolRecall.minTasks}`);
    } else {
      const recall = (essentialVisible / essentialTotal).toFixed(6);
      observed = `recall ${recall} (${essentialVisible}/${essentialTotal} across ${tasks} tasks)`;
      if (Number(recall) >= Number(profile.toolRecall.minRecall)) {
        status = 'pass';
        reasons.push(`recall ${recall} meets ${profile.toolRecall.minRecall}`);
      } else {
        status = 'fail';
        reasons.push(`recall ${recall} is below ${profile.toolRecall.minRecall}`);
      }
    }
    gates.push({
      gate: 'toolRecall',
      status,
      observed,
      requirement: `essential tool recall >= ${profile.toolRecall.minRecall} over >= ${profile.toolRecall.minTasks} tasks`,
      method: 'measured ratio',
      reasons,
    });
  }

  // No-route rate.
  {
    const { tasks, noRoute } = measurement.noRoute;
    const reasons: string[] = [];
    let status: GateStatus;
    let observed: string;
    if (tasks < profile.noRoute.minTasks) {
      status = 'insufficient-power';
      observed = `${noRoute}/${tasks} tasks`;
      reasons.push(`tasks ${tasks} below the required ${profile.noRoute.minTasks}`);
    } else {
      const rate = (noRoute / tasks).toFixed(6);
      observed = `rate ${rate} (${noRoute}/${tasks})`;
      if (Number(rate) <= Number(profile.noRoute.maxRate)) {
        status = 'pass';
        reasons.push(`rate ${rate} is at or below ${profile.noRoute.maxRate}`);
      } else {
        status = 'fail';
        reasons.push(`rate ${rate} exceeds ${profile.noRoute.maxRate}`);
      }
    }
    gates.push({
      gate: 'noRoute',
      status,
      observed,
      requirement: `no-route rate <= ${profile.noRoute.maxRate} over >= ${profile.noRoute.minTasks} tasks`,
      method: 'measured ratio',
      reasons,
    });
  }

  // Overall: any failure fails; otherwise power and evidence gaps block claims.
  const failed = gates.filter((gate) => gate.status === 'fail').map((gate) => gate.gate);
  const underpowered = gates
    .filter((gate) => gate.status === 'insufficient-power')
    .map((gate) => gate.gate);
  const noEvidence = gates
    .filter((gate) => gate.status === 'insufficient-evidence')
    .map((gate) => gate.gate);
  let overallStatus: GateStatus;
  let statement: string;
  if (failed.length > 0) {
    overallStatus = 'fail';
    statement = `Production claims are blocked: failed gates ${failed.join(', ')}.`;
  } else if (underpowered.length > 0) {
    overallStatus = 'insufficient-power';
    statement = `Production claims are blocked: insufficient power on ${underpowered.join(', ')}. Development continues; rerun the pre-registered evaluation with the required sample.`;
  } else if (noEvidence.length > 0) {
    overallStatus = 'insufficient-evidence';
    statement = `Production claims are blocked: missing evidence for ${noEvidence.join(', ')}.`;
  } else {
    overallStatus = 'pass';
    statement =
      'Every gate passes on this measurement. With provisional gate values, recalibrate from the pre-registered live run before any production claim.';
  }

  // Stopping rule (pre-registered conditions, evaluated for consistency).
  const stopReasons: string[] = [];
  const spendNanos = parseDecimalToNanos(measurement.spend.total);
  const capNanos = parseDecimalToNanos(profile.stoppingRule.maxSpendUsd);
  if (measurement.spend.currency !== 'USD') {
    stopReasons.push(`spend currency ${measurement.spend.currency} is not USD; cap not evaluated`);
  } else if (spendNanos !== undefined && capNanos !== undefined && spendNanos >= capNanos) {
    stopReasons.push(
      `spend ${measurement.spend.total} USD reached the cap ${profile.stoppingRule.maxSpendUsd}`,
    );
  }
  const qualityGate = gates.find((gate) => gate.gate === 'quality');
  if (
    profile.stoppingRule.stopOnQualityFailure &&
    qualityGate?.status === 'fail' &&
    measurement.pairedTasks >= profile.quality.minPairedTasks
  ) {
    stopReasons.push(
      'quality lower bound is already below the tolerated margin at the required sample size',
    );
  }

  return {
    reportVersion: 'launch-gate-report.v1',
    gateVersion: gateFile.gateVersion,
    gateStatus: gateFile.status,
    runId: measurement.runId,
    profile: measurement.profile,
    baselineKind: measurement.baselineKind,
    generatedAt,
    gates,
    overall: {
      status: overallStatus,
      productionClaimBlocked: overallStatus !== 'pass',
      statement,
    },
    stopping: {
      evaluated: stopReasons.length > 0 || measurement.pairedTasks > 0,
      stop: stopReasons.length > 0,
      reasons: stopReasons,
    },
    derivationNotes: [
      profile.quality.derivation,
      profile.cost.derivation,
      profile.latency.derivation,
      profile.reliability.derivation,
      profile.toolRecall.derivation,
      profile.noRoute.derivation,
    ],
  };
}

/** Validate the gates config file. */
export function validateGatesConfig(
  value: unknown,
  file: string,
): { ok: true; value: GatesConfigFile } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, '$', 'config must be an object')] };
  for (const field of ['gateFile', 'measurementFile', 'outDir', 'reportBaseName']) {
    requireString(errors, file, field, value[field]);
  }
  if (value['fixedNow'] !== undefined && Number.isNaN(Date.parse(value['fixedNow'] as string))) {
    errors.push(err(file, 'fixedNow', 'must be an ISO timestamp when present'));
  }
  if (errors.length > 0) return { ok: false, errors };
  return {
    ok: true,
    value: {
      gateFile: value['gateFile'] as string,
      measurementFile: value['measurementFile'] as string,
      outDir: value['outDir'] as string,
      reportBaseName: value['reportBaseName'] as string,
      ...(typeof value['fixedNow'] === 'string' ? { fixedNow: value['fixedNow'] as string } : {}),
    },
  };
}

/** Canonical JSON for a gate report. */
export function renderGateReportJson(report: GateReport): string {
  return canonicalJson(report);
}

/** Markdown companion for a gate report. */
export function renderGateReportMarkdown(report: GateReport): string {
  const lines: string[] = [];
  lines.push(`# Launch-gate report ${report.runId}`);
  lines.push('');
  lines.push(
    `- Profile: ${report.profile}; baseline: ${report.baselineKind}; gate file status: **${report.gateStatus}**.`,
  );
  lines.push(`- Overall: **${report.overall.status}** — ${report.overall.statement}`);
  lines.push(
    `- Stopping rule: ${report.stopping.stop ? `stop (${report.stopping.reasons.join('; ')})` : 'no stop condition met'}.`,
  );
  lines.push('');
  lines.push('| Gate | Status | Observed | Requirement | Method |');
  lines.push('| --- | --- | --- | --- | --- |');
  for (const gate of report.gates) {
    lines.push(
      `| ${gate.gate} | ${gate.status} | ${gate.observed} | ${gate.requirement} | ${gate.method} |`,
    );
  }
  lines.push('');
  for (const gate of report.gates) {
    for (const reason of gate.reasons) lines.push(`- **${gate.gate}**: ${reason}`);
  }
  lines.push('');
  lines.push('## Value derivations (provisional until the pre-registered live run)');
  lines.push('');
  for (const note of report.derivationNotes) lines.push(`- ${note}`);
  lines.push('');
  return lines.join('\n');
}

/** Load and validate the gate file a config names. */
export function loadGateFile(
  config: GatesConfigFile,
  configDir: string,
): { ok: true; value: GateFile } | { ok: false; errors: ConfigError[] } {
  return loadJson(config.gateFile, configDir, validateGateFile);
}

/** Load and validate the measurement a config names. */
export function loadGateMeasurement(
  config: GatesConfigFile,
  configDir: string,
): { ok: true; value: GateMeasurement } | { ok: false; errors: ConfigError[] } {
  return loadJson(config.measurementFile, configDir, validateGateMeasurement);
}

function loadJson<T>(
  relative: string,
  configDir: string,
  validate: (
    value: unknown,
    file: string,
  ) => { ok: true; value: T } | { ok: false; errors: ConfigError[] },
): { ok: true; value: T } | { ok: false; errors: ConfigError[] } {
  const path = resolve(configDir, relative);
  let raw: string;
  try {
    raw = readFileSync(path, 'utf8');
  } catch (error) {
    return {
      ok: false,
      errors: [
        err(
          path,
          '$',
          `cannot read file: ${error instanceof Error ? error.message : String(error)}`,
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
        err(path, '$', `invalid JSON: ${error instanceof Error ? error.message : String(error)}`),
      ],
    };
  }
  return validate(parsed, path);
}

/** SHA-256 helper for evidence records that need it. */
export function gatesFileSha256(bytes: string | Buffer): string {
  return createHash('sha256').update(bytes).digest('hex');
}
