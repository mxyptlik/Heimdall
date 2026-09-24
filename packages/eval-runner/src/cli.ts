#!/usr/bin/env node
// Evaluation CLI (T041): `heimdall-eval run --config <file>`.
//
// Exit codes: 0 when the run completes and the report is written (task
// failures are data, not run failures); 1 for config, budget, credential, or
// infrastructure failures. Paid execution needs both `mode: live` and
// `--live`; credentials come from the environment and only their names ever
// reach the report.
import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadInputs } from './config.js';
import { writeReportFiles } from './report.js';
import { runEvaluation } from './runner.js';

function usage(): string {
  return [
    'heimdall-eval run --config <file> [--allow-test <reason>] [--live]',
    '',
    '  --config       run configuration JSON (required)',
    '  --allow-test   authorize the sealed test split with a recorded reason',
    '  --live         confirm paid live execution (also requires mode: live)',
    '',
    'Live mode reads HEIMDALL_BASE_URL and HEIMDALL_API_KEY from the',
    'environment and fails loudly when either is absent.',
  ].join('\n');
}

function fail(message: string): never {
  console.error(`heimdall-eval: ${message}`);
  process.exit(1);
}

export interface ParsedArgs {
  readonly configPath: string;
  readonly allowTestReason?: string;
  readonly live: boolean;
}

/** Parse CLI args without side effects. Unknown or incomplete input is an error value, never a throw. */
export function parseArgs(
  argv: string[],
): { ok: true; value: { command: 'run'; args: ParsedArgs } } | { ok: false; error: string } {
  const [command, ...rest] = argv;
  if (command !== 'run') return { ok: false, error: usage() };
  let configPath: string | undefined;
  let allowTestReason: string | undefined;
  let live = false;
  for (let i = 0; i < rest.length; i += 1) {
    const arg = rest[i] as string;
    if (arg === '--config') {
      configPath = rest[i + 1];
      i += 1;
    } else if (arg === '--allow-test') {
      allowTestReason = rest[i + 1];
      i += 1;
    } else if (arg === '--live') {
      live = true;
    } else {
      return { ok: false, error: `unknown argument ${JSON.stringify(arg)}\n${usage()}` };
    }
  }
  if (configPath === undefined) return { ok: false, error: `--config is required\n${usage()}` };
  if (allowTestReason !== undefined && allowTestReason.trim().length === 0) {
    return { ok: false, error: '--allow-test needs a non-empty reason (recorded in the report)' };
  }
  return {
    ok: true,
    value: {
      command: 'run',
      args: {
        configPath,
        ...(allowTestReason === undefined ? {} : { allowTestReason }),
        live,
      },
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

export async function main(argv: string[], env: Record<string, string | undefined>): Promise<void> {
  const parsed = parseArgs(argv);
  if (!parsed.ok) fail(parsed.error);
  const { configPath, allowTestReason, live } = parsed.value.args;
  const loaded = loadInputs(configPath);
  if (!loaded.ok) {
    fail(`${loaded.error.file}: ${loaded.error.field}: ${loaded.error.reason}`);
  }
  const inputs = loaded.value;
  if (inputs.config.mode === 'live' && !live) {
    fail('config mode is live but --live was not passed: paid execution must be explicit');
  }
  if (inputs.config.mode === 'replay' && live) {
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
    ...(allowTestReason === undefined ? {} : { allowTestReason }),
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

if (process.argv[1] !== undefined && fileURLToPath(import.meta.url) === resolve(process.argv[1])) {
  await main(process.argv.slice(2), process.env as Record<string, string | undefined>);
}
