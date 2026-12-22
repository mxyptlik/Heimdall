#!/usr/bin/env node
// Evaluation CLI (T041/T042).
//
//   heimdall-eval run --config <file> [--allow-test <reason>] [--live]
//   heimdall-eval calibrate --config <file>
//
// Exit codes: 0 when the run completes and its artifacts are written (task
// failures and unresolved calibration questions are data, not run failures);
// 1 for config, budget, credential, or infrastructure failures. Paid
// execution needs both `mode: live` and `--live`; credentials come from the
// environment and only their names ever reach the report.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadInputs, readJsonFile } from './config.js';
import {
  calibrate,
  loadCalibrationDataset,
  renderCalibrationJson,
  renderCalibrationMarkdown,
  renderThresholdsJson,
  validateCalibrationConfig,
} from './calibration.js';
import {
  analyzeAblation,
  loadAblationDataset,
  loadAblationObservations,
  renderAblationJson,
  renderAblationMarkdown,
  validateAblationConfig,
} from './ablation.js';
import {
  evaluateEstimator,
  fitEstimator,
  loadTraceDataset,
  renderEstimatorJson,
  renderEstimatorMarkdown,
  renderEvaluationJson,
  renderEvaluationMarkdown,
  splitTraceDataset,
  validateEstimatorConfig,
} from './task-estimator.js';
import {
  evaluateGates,
  loadGateFile,
  loadGateMeasurement,
  renderGateReportJson,
  renderGateReportMarkdown,
  validateGatesConfig,
} from './gates.js';
import { writeReportFiles } from './report.js';
import { runEvaluation } from './runner.js';

function usage(): string {
  return [
    'heimdall-eval run --config <file> [--allow-test <reason>] [--live]',
    'heimdall-eval calibrate --config <file>',
    'heimdall-eval ablate --config <file>',
    'heimdall-eval estimate --config <file>',
    'heimdall-eval gates --config <file>',
    '',
    '  run --config       run configuration JSON (required)',
    '  run --allow-test   authorize the sealed test split with a recorded reason',
    '  run --live         confirm paid live execution (also requires mode: live)',
    '  calibrate --config classifier calibration configuration JSON (required)',
    '  ablate --config    tool-selection ablation configuration JSON (required)',
    '  estimate --config  task-cost estimator configuration JSON (required)',
    '  gates --config     launch-gate evaluation configuration JSON (required)',
    '',
    'Live mode reads HEIMDALL_BASE_URL and HEIMDALL_API_KEY from the',
    'environment and fails loudly when either is absent.',
  ].join('\n');
}

function fail(message: string): never {
  console.error(`heimdall-eval: ${message}`);
  process.exit(1);
}

export interface ParsedRunArgs {
  readonly configPath: string;
  readonly allowTestReason?: string;
  readonly live: boolean;
}

export interface ParsedCalibrateArgs {
  readonly configPath: string;
}

export interface ParsedAblateArgs {
  readonly configPath: string;
}

export interface ParsedEstimateArgs {
  readonly configPath: string;
}

export interface ParsedGatesArgs {
  readonly configPath: string;
}

export type ParsedArgs =
  | { readonly ok: true; readonly command: 'run'; readonly args: ParsedRunArgs }
  | { readonly ok: true; readonly command: 'calibrate'; readonly args: ParsedCalibrateArgs }
  | { readonly ok: true; readonly command: 'ablate'; readonly args: ParsedAblateArgs }
  | { readonly ok: true; readonly command: 'estimate'; readonly args: ParsedEstimateArgs }
  | { readonly ok: true; readonly command: 'gates'; readonly args: ParsedGatesArgs }
  | { readonly ok: false; readonly error: string };

/** Parse CLI args without side effects. Unknown or incomplete input is an error value, never a throw. */
export function parseArgs(argv: string[]): ParsedArgs {
  const [command, ...rest] = argv;
  if (
    command !== 'run' &&
    command !== 'calibrate' &&
    command !== 'ablate' &&
    command !== 'estimate' &&
    command !== 'gates'
  ) {
    return { ok: false, error: usage() };
  }
  let configPath: string | undefined;
  let allowTestReason: string | undefined;
  let live = false;
  for (let i = 0; i < rest.length; i += 1) {
    const arg = rest[i] as string;
    if (arg === '--config') {
      configPath = rest[i + 1];
      i += 1;
    } else if (arg === '--allow-test' && command === 'run') {
      allowTestReason = rest[i + 1];
      i += 1;
    } else if (arg === '--live' && command === 'run') {
      live = true;
    } else {
      return { ok: false, error: `unknown argument ${JSON.stringify(arg)}\n${usage()}` };
    }
  }
  if (configPath === undefined) return { ok: false, error: `--config is required\n${usage()}` };
  if (command === 'calibrate') {
    return { ok: true, command: 'calibrate', args: { configPath } };
  }
  if (command === 'ablate') {
    return { ok: true, command: 'ablate', args: { configPath } };
  }
  if (command === 'estimate') {
    return { ok: true, command: 'estimate', args: { configPath } };
  }
  if (command === 'gates') {
    return { ok: true, command: 'gates', args: { configPath } };
  }
  if (allowTestReason !== undefined && allowTestReason.trim().length === 0) {
    return { ok: false, error: '--allow-test needs a non-empty reason (recorded in the report)' };
  }
  return {
    ok: true,
    command: 'run',
    args: {
      configPath,
      ...(allowTestReason === undefined ? {} : { allowTestReason }),
      live,
    },
  };
}

export interface LiveCreds {
  readonly baseUrl: string;
  readonly apiKey: string;
}

/**
 * Resolve live credentials from the environment. Returns the missing NAMES
 * on failure; values are never included in any output.
 */
export function resolveLiveCreds(
  env: Record<string, string | undefined>,
): { ok: true; value: LiveCreds } | { ok: false; missing: string[] } {
  const baseUrl = env['HEIMDALL_BASE_URL'];
  const apiKey = env['HEIMDALL_API_KEY'];
  const missing = [
    ...(baseUrl === undefined || baseUrl.length === 0 ? ['HEIMDALL_BASE_URL'] : []),
    ...(apiKey === undefined || apiKey.length === 0 ? ['HEIMDALL_API_KEY'] : []),
  ];
  if (missing.length > 0) return { ok: false, missing };
  return { ok: true, value: { baseUrl: baseUrl as string, apiKey: apiKey as string } };
}

async function runCommand(
  args: ParsedRunArgs,
  env: Record<string, string | undefined>,
): Promise<void> {
  const loaded = loadInputs(args.configPath);
  if (!loaded.ok) {
    fail(`${loaded.error.file}: ${loaded.error.field}: ${loaded.error.reason}`);
  }
  const inputs = loaded.value;
  if (inputs.config.mode === 'live' && !args.live) {
    fail('config mode is live but --live was not passed: paid execution must be explicit');
  }
  if (inputs.config.mode === 'replay' && args.live) {
    fail('config mode is replay but --live was passed: refusing contradictory run');
  }
  let liveCreds: LiveCreds | undefined;
  if (inputs.config.mode === 'live') {
    const resolved = resolveLiveCreds(env);
    if (!resolved.ok) {
      fail(
        `live mode requires credentials: missing ${resolved.missing.join(', ')} (set them in the environment; values are never logged)`,
      );
    }
    liveCreds = resolved.value;
  }
  const report = await runEvaluation(inputs, {
    ...(args.allowTestReason === undefined ? {} : { allowTestReason: args.allowTestReason }),
    ...(liveCreds === undefined ? {} : { live: liveCreds }),
  });
  const written = writeReportFiles(inputs.config.outDir, report);
  const done = report.aggregates
    .map(
      (aggregate) => `${aggregate.configName}: ${aggregate.completed}/${aggregate.tasks} completed`,
    )
    .join('; ');
  console.log(`eval ${report.runId} ${report.mode}: ${done} (wrote ${written.join(', ')})`);
}

function calibrateCommand(args: ParsedCalibrateArgs): void {
  const configPath = resolve(args.configPath);
  const raw = readJsonFile(configPath);
  if (!raw.ok) fail(`${raw.error.file}: ${raw.error.field}: ${raw.error.reason}`);
  const validated = validateCalibrationConfig(raw.value, configPath);
  if (!validated.ok) {
    fail(
      validated.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const config = validated.value;
  const configDir = dirname(configPath);
  const dataset = loadCalibrationDataset(config, configDir);
  if (!dataset.ok) {
    fail(
      dataset.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const generatedAt = config.fixedNow ?? new Date().toISOString();
  const result = calibrate({
    calibrationId: config.calibrationId,
    dataset: dataset.value,
    targets: config.targets,
    datasetSha256: dataset.sha256,
    generatedAt,
  });
  const outDir = resolve(configDir, config.outDir);
  mkdirSync(outDir, { recursive: true });
  const thresholdsPath = resolve(outDir, 'thresholds.json');
  const reportJsonPath = resolve(outDir, 'calibration-report.json');
  const reportMdPath = resolve(outDir, 'calibration-report.md');
  writeFileSync(thresholdsPath, renderThresholdsJson(result.thresholds));
  writeFileSync(reportJsonPath, renderCalibrationJson(result.report));
  writeFileSync(reportMdPath, renderCalibrationMarkdown(result.report));
  const resolvedCount = Object.keys(result.thresholds.noul).length;
  const unresolved = result.thresholds.unresolved.length;
  console.log(
    `calibrate ${result.report.calibrationId} ${result.report.status}: ${resolvedCount} threshold(s) resolved, ${unresolved} unresolved over ${result.report.totals.cases} cases (wrote ${thresholdsPath}, ${reportJsonPath}, ${reportMdPath})`,
  );
}

function ablateCommand(args: ParsedAblateArgs): void {
  const configPath = resolve(args.configPath);
  const raw = readJsonFile(configPath);
  if (!raw.ok) fail(`${raw.error.file}: ${raw.error.field}: ${raw.error.reason}`);
  const validated = validateAblationConfig(raw.value, configPath);
  if (!validated.ok) {
    fail(
      validated.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const config = validated.value;
  const configDir = dirname(configPath);
  const dataset = loadAblationDataset(config, configDir);
  if (!dataset.ok) {
    fail(
      dataset.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const observations = loadAblationObservations(config, dataset.value, dataset.sha256, configDir);
  if (!observations.ok) {
    fail(
      observations.errors
        .map((error) => `${error.file}: ${error.field}: ${error.reason}`)
        .join('\n'),
    );
  }
  const generatedAt = config.fixedNow ?? new Date().toISOString();
  const report = analyzeAblation({
    ablationId: config.ablationId,
    dataset: dataset.value,
    observations: observations.value,
    datasetSha256: dataset.sha256,
    generatedAt,
  });
  const outDir = resolve(configDir, config.outDir);
  mkdirSync(outDir, { recursive: true });
  const jsonPath = resolve(outDir, 'tool-selection-report.json');
  const mdPath = resolve(outDir, 'tool-selection-report.md');
  writeFileSync(jsonPath, renderAblationJson(report));
  writeFileSync(mdPath, renderAblationMarkdown(report));
  const recommended = report.settings.recommendedConfig ?? 'none';
  const rejected = report.verdicts.filter((verdict) => verdict.verdict === 'rejected').length;
  console.log(
    `ablate ${report.ablationId} ${report.status}: recommended ${recommended}, ${rejected} rejected config(s) (wrote ${jsonPath}, ${mdPath})`,
  );
}

function estimateCommand(args: ParsedEstimateArgs): void {
  const configPath = resolve(args.configPath);
  const raw = readJsonFile(configPath);
  if (!raw.ok) fail(`${raw.error.file}: ${raw.error.field}: ${raw.error.reason}`);
  const validated = validateEstimatorConfig(raw.value, configPath);
  if (!validated.ok) {
    fail(
      validated.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const config = validated.value;
  const configDir = dirname(configPath);
  const dataset = loadTraceDataset(config, configDir);
  if (!dataset.ok) {
    fail(
      dataset.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const generatedAt = config.fixedNow ?? new Date().toISOString();
  const split = splitTraceDataset(dataset.value);
  const artifact = fitEstimator({
    estimatorId: config.estimatorId,
    dataset: split.fit,
    params: config.params,
    datasetSha256: dataset.sha256,
    generatedAt,
  });
  const evaluation = evaluateEstimator({ artifact, dataset: split.holdout, generatedAt });
  const outDir = resolve(configDir, config.outDir);
  mkdirSync(outDir, { recursive: true });
  const artifactPath = resolve(outDir, 'task-cost-estimator.json');
  const evaluationJsonPath = resolve(outDir, 'task-cost-evaluation.json');
  const evaluationMdPath = resolve(outDir, 'task-cost-evaluation.md');
  writeFileSync(artifactPath, renderEstimatorJson(artifact));
  writeFileSync(evaluationJsonPath, renderEvaluationJson(evaluation));
  writeFileSync(evaluationMdPath, renderEvaluationMarkdown(evaluation));
  console.log(
    `estimate ${artifact.estimatorId} ${artifact.status}: ${evaluation.overall.beats} beat / ${evaluation.overall.doesNotBeat} does-not-beat / ${evaluation.overall.insufficient} insufficient (wrote ${artifactPath}, ${evaluationJsonPath}, ${evaluationMdPath})`,
  );
}

function gatesCommand(args: ParsedGatesArgs): void {
  const configPath = resolve(args.configPath);
  const raw = readJsonFile(configPath);
  if (!raw.ok) fail(`${raw.error.file}: ${raw.error.field}: ${raw.error.reason}`);
  const validated = validateGatesConfig(raw.value, configPath);
  if (!validated.ok) {
    fail(
      validated.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const config = validated.value;
  const configDir = dirname(configPath);
  const gateFile = loadGateFile(config, configDir);
  if (!gateFile.ok) {
    fail(
      gateFile.errors.map((error) => `${error.file}: ${error.field}: ${error.reason}`).join('\n'),
    );
  }
  const measurement = loadGateMeasurement(config, configDir);
  if (!measurement.ok) {
    fail(
      measurement.errors
        .map((error) => `${error.file}: ${error.field}: ${error.reason}`)
        .join('\n'),
    );
  }
  const generatedAt = config.fixedNow ?? new Date().toISOString();
  const report = evaluateGates({
    gateFile: gateFile.value,
    measurement: measurement.value,
    generatedAt,
  });
  const outDir = resolve(configDir, config.outDir);
  mkdirSync(outDir, { recursive: true });
  const jsonPath = resolve(outDir, `${config.reportBaseName}.json`);
  const mdPath = resolve(outDir, `${config.reportBaseName}.md`);
  writeFileSync(jsonPath, renderGateReportJson(report));
  writeFileSync(mdPath, renderGateReportMarkdown(report));
  console.log(
    `gates ${report.runId} ${report.profile}: ${report.overall.status}${report.overall.productionClaimBlocked ? ' (production claims blocked)' : ''} (wrote ${jsonPath}, ${mdPath})`,
  );
}

export async function main(argv: string[], env: Record<string, string | undefined>): Promise<void> {
  const parsed = parseArgs(argv);
  if (!parsed.ok) fail(parsed.error);
  if (parsed.command === 'calibrate') {
    calibrateCommand(parsed.args);
    return;
  }
  if (parsed.command === 'ablate') {
    ablateCommand(parsed.args);
    return;
  }
  if (parsed.command === 'estimate') {
    estimateCommand(parsed.args);
    return;
  }
  if (parsed.command === 'gates') {
    gatesCommand(parsed.args);
    return;
  }
  await runCommand(parsed.args, env);
}

if (process.argv[1] !== undefined && fileURLToPath(import.meta.url) === resolve(process.argv[1])) {
  await main(process.argv.slice(2), process.env as Record<string, string | undefined>);
}
