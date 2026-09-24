// T046 benchmark harness. Sample accounting is explicit — attempted,
// recorded, failures, and a skip reason — so a benchmark cannot hide failures
// by dropping samples. Percentiles are nearest-rank over recorded samples;
// warmups are counted and reported separately. Environment is captured with
// every report so numbers are attributable to a machine and toolchain.
import { performance } from 'node:perf_hooks';
import os from 'node:os';
import { canonicalize } from '@heimdall/contracts';

export interface ScenarioSample {
  readonly ok: boolean;
  readonly latencyMs: number;
  readonly waitMs: number;
  readonly detail: Readonly<Record<string, number>>;
}

export interface ScenarioResult {
  readonly name: string;
  readonly description: string;
  readonly attempted: number;
  readonly warmupIterations: number;
  readonly recorded: number;
  readonly failures: number;
  readonly skippedReason: string | null;
  readonly p50Ms: number;
  readonly p95Ms: number;
  readonly p99Ms: number;
  readonly minMs: number;
  readonly maxMs: number;
  readonly meanMs: number;
  readonly waitP95Ms: number;
  readonly detail: Readonly<Record<string, number>>;
  readonly notes: readonly string[];
}

export interface BenchEnvironment {
  readonly capturedAt: string;
  readonly nodeVersion: string;
  readonly v8Version: string;
  readonly platform: string;
  readonly release: string;
  readonly arch: string;
  readonly cpuModel: string;
  readonly cpuCount: number;
  readonly totalMemoryMb: number;
  readonly freeMemoryMb: number;
  readonly vitestVersion: string;
  readonly postgresConfigured: boolean;
}

export interface BenchSloProposal {
  readonly scenario: string;
  readonly metric: string;
  readonly proposal: string;
  readonly derivation: string;
}

export interface BenchBottleneck {
  readonly scenario: string;
  readonly measured: string;
  readonly observation: string;
}

export interface BenchReport {
  readonly reportVersion: 'load-benchmarks.v1';
  readonly generatedAt: string;
  readonly environment: BenchEnvironment;
  readonly scenarios: readonly ScenarioResult[];
  readonly sloProposals: readonly BenchSloProposal[];
  readonly bottlenecks: readonly BenchBottleneck[];
  readonly optimizationPolicy: string;
}

/** Nearest-rank percentile over sorted values; empty input yields 0. */
export function percentileNearestRank(values: readonly number[], pct: number): number {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const rank = Math.ceil((pct / 100) * sorted.length);
  const index = Math.min(sorted.length, Math.max(1, rank)) - 1;
  return sorted[index] as number;
}

function round3(value: number): number {
  return Math.round(value * 1000) / 1000;
}

function mean(values: readonly number[]): number {
  if (values.length === 0) return 0;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

export function environmentSnapshot(vitestVersion: string): BenchEnvironment {
  const cpus = os.cpus();
  return {
    capturedAt: new Date().toISOString(),
    nodeVersion: process.version,
    v8Version: process.versions.v8,
    platform: process.platform,
    release: os.release(),
    arch: process.arch,
    cpuModel: cpus[0]?.model ?? 'unknown',
    cpuCount: cpus.length,
    totalMemoryMb: Math.round(os.totalmem() / (1024 * 1024)),
    freeMemoryMb: Math.round(os.freemem() / (1024 * 1024)),
    vitestVersion,
    postgresConfigured: (process.env['TEST_DATABASE_URL'] ?? '').length > 0,
  };
}

export interface RunScenarioOptions {
  readonly name: string;
  readonly description: string;
  readonly iterations: number;
  readonly warmup?: number;
  readonly concurrency?: number;
  /** One measured call. Throwing records a failure; it never drops the sample. */
  readonly fn: (index: number) => Promise<Readonly<Record<string, number>> | void>;
}

/** Run one scenario and return its accounting and percentiles. */
export async function runScenario(options: RunScenarioOptions): Promise<ScenarioResult> {
  const { name, description, iterations, warmup = 0, concurrency = 1 } = options;
  if (iterations < 1) throw new Error(`scenario ${name} needs at least one iteration`);
  if (concurrency < 1) throw new Error(`scenario ${name} needs concurrency >= 1`);
  const samples: ScenarioSample[] = [];
  const notes: string[] = [];
  const detailTotals: Record<string, number> = {};
  let warmupFailures = 0;

  const runOne = async (index: number, batchStartMs: number): Promise<void> => {
    const waitMs = performance.now() - batchStartMs;
    const start = performance.now();
    try {
      const detail = (await options.fn(index)) ?? {};
      const latencyMs = performance.now() - start;
      samples.push({ ok: true, latencyMs, waitMs, detail });
      for (const [key, value] of Object.entries(detail)) {
        detailTotals[key] = (detailTotals[key] ?? 0) + value;
      }
    } catch (error) {
      const latencyMs = performance.now() - start;
      samples.push({ ok: false, latencyMs, waitMs, detail: {} });
      notes.push(
        `iteration ${index} failed: ${error instanceof Error ? error.message : String(error)}`,
      );
    }
  };

  for (let index = 0; index < warmup; index += 1) {
    try {
      await options.fn(index);
    } catch (error) {
      warmupFailures += 1;
      notes.push(
        `warmup ${index} failed: ${error instanceof Error ? error.message : String(error)}`,
      );
    }
  }

  let completed = 0;
  while (completed < iterations) {
    const batchStartMs = performance.now();
    const size = Math.min(concurrency, iterations - completed);
    const batch = Array.from({ length: size }, (_, offset) => completed + offset);
    await Promise.all(batch.map((index) => runOne(index, batchStartMs)));
    completed += size;
  }

  const latencies = samples.map((sample) => sample.latencyMs);
  const waits = samples.map((sample) => sample.waitMs);
  const failures = samples.filter((sample) => !sample.ok).length;
  if (warmupFailures > 0)
    notes.push(`${warmupFailures} warmup failure(s) are not silently dropped`);
  return {
    name,
    description,
    attempted: warmup + iterations,
    warmupIterations: warmup,
    recorded: samples.length,
    failures,
    skippedReason: null,
    p50Ms: round3(percentileNearestRank(latencies, 50)),
    p95Ms: round3(percentileNearestRank(latencies, 95)),
    p99Ms: round3(percentileNearestRank(latencies, 99)),
    minMs: round3(latencies.length === 0 ? 0 : Math.min(...latencies)),
    maxMs: round3(latencies.length === 0 ? 0 : Math.max(...latencies)),
    meanMs: round3(mean(latencies)),
    waitP95Ms: round3(percentileNearestRank(waits, 95)),
    detail: detailTotals,
    notes,
  };
}

/** A scenario that could not run on this machine, recorded with its reason. */
export function skippedScenario(name: string, description: string, reason: string): ScenarioResult {
  return {
    name,
    description,
    attempted: 0,
    warmupIterations: 0,
    recorded: 0,
    failures: 0,
    skippedReason: reason,
    p50Ms: 0,
    p95Ms: 0,
    p99Ms: 0,
    minMs: 0,
    maxMs: 0,
    meanMs: 0,
    waitP95Ms: 0,
    detail: {},
    notes: [],
  };
}

/** Invariant violations for a benchmark report; empty means the report is sound. */
export function benchmarkInvariantViolations(report: BenchReport): string[] {
  const violations: string[] = [];
  const environment = report.environment;
  for (const field of ['nodeVersion', 'platform', 'arch', 'cpuModel', 'vitestVersion'] as const) {
    if (environment[field].length === 0) violations.push(`environment.${field} is empty`);
  }
  for (const scenario of report.scenarios) {
    const label = `scenario ${scenario.name}`;
    if (scenario.skippedReason !== null) {
      if (scenario.skippedReason.trim().length === 0)
        violations.push(`${label}: empty skip reason`);
      if (scenario.recorded !== 0 || scenario.failures !== 0) {
        violations.push(`${label}: skipped scenarios must not record samples`);
      }
      continue;
    }
    if (scenario.recorded !== scenario.attempted - scenario.warmupIterations) {
      violations.push(
        `${label}: recorded ${scenario.recorded} does not equal attempted ${scenario.attempted} minus warmups ${scenario.warmupIterations}`,
      );
    }
    if (scenario.failures > 0) {
      violations.push(`${label}: ${scenario.failures} failure(s): ${scenario.notes.join('; ')}`);
    }
    if (!(scenario.p50Ms <= scenario.p95Ms && scenario.p95Ms <= scenario.p99Ms)) {
      violations.push(
        `${label}: percentiles are not monotonic (${scenario.p50Ms}, ${scenario.p95Ms}, ${scenario.p99Ms})`,
      );
    }
    for (const [field, value] of Object.entries({
      p50Ms: scenario.p50Ms,
      p95Ms: scenario.p95Ms,
      p99Ms: scenario.p99Ms,
      minMs: scenario.minMs,
      maxMs: scenario.maxMs,
      meanMs: scenario.meanMs,
    })) {
      if (!Number.isFinite(value) || value < 0) violations.push(`${label}: ${field} is not finite`);
    }
  }
  return violations;
}

/**
 * SLO proposals derived mechanically from measured percentiles: alert at 2x
 * measured p99 rounded up to 10 ms, capped at the T045 launch gate (the hard
 * ceiling). Proposals are for alerting, not launch decisions; rationale is
 * recorded per proposal.
 */
export function deriveSloProposals(
  scenarios: readonly ScenarioResult[],
  launchGateMs: number,
): BenchSloProposal[] {
  const proposals: BenchSloProposal[] = [];
  for (const scenario of scenarios) {
    if (scenario.skippedReason !== null) continue;
    const headroom = Math.max(10, Math.ceil((scenario.p99Ms * 2) / 10) * 10);
    const capped = Math.min(headroom, launchGateMs);
    proposals.push({
      scenario: scenario.name,
      metric: 'latency-ms',
      proposal: `alert when p99 exceeds ${capped} ms`,
      derivation:
        headroom < launchGateMs
          ? `2x measured p99 (${scenario.p99Ms} ms) rounded up to 10 ms; the T045 launch gate ${launchGateMs} ms remains the hard ceiling`
          : `measured p99 ${scenario.p99Ms} ms is at or above half the T045 launch gate ${launchGateMs} ms; alert at the gate and treat the scenario as an optimization candidate`,
    });
  }
  return proposals;
}

/** Canonical JSON and a markdown companion for a benchmark report. */
export function renderBenchReport(report: BenchReport): { json: string; markdown: string } {
  const lines: string[] = [];
  lines.push(`# Gateway load benchmarks (${report.generatedAt})`);
  lines.push('');
  lines.push(
    `- Environment: Node ${report.environment.nodeVersion} (V8 ${report.environment.v8Version}), ${report.environment.platform} ${report.environment.release} ${report.environment.arch}, ${report.environment.cpuModel} x${report.environment.cpuCount}, ${report.environment.totalMemoryMb} MB RAM (${report.environment.freeMemoryMb} MB free at capture), vitest ${report.environment.vitestVersion}, PostgreSQL configured: ${report.environment.postgresConfigured}.`,
  );
  lines.push('');
  lines.push('| Scenario | n | Failures | p50 | p95 | p99 | max | mean | wait p95 |');
  lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- |');
  for (const scenario of report.scenarios) {
    if (scenario.skippedReason !== null) {
      lines.push(`| ${scenario.name} | — | — | — | — | — | — | — | — |`);
      lines.push(`| ^ | skipped: ${scenario.skippedReason} | | | | | | | |`);
      continue;
    }
    lines.push(
      `| ${scenario.name} | ${scenario.recorded} | ${scenario.failures} | ${scenario.p50Ms} ms | ${scenario.p95Ms} ms | ${scenario.p99Ms} ms | ${scenario.maxMs} ms | ${scenario.meanMs} ms | ${scenario.waitP95Ms} ms |`,
    );
  }
  lines.push('');
  lines.push('## SLO proposals (derived, not launch gates)');
  lines.push('');
  for (const proposal of report.sloProposals) {
    lines.push(`- **${proposal.scenario}**: ${proposal.proposal} — ${proposal.derivation}.`);
  }
  lines.push('');
  lines.push('## Measured bottlenecks');
  lines.push('');
  for (const bottleneck of report.bottlenecks) {
    lines.push(`- **${bottleneck.scenario}** (${bottleneck.measured}): ${bottleneck.observation}`);
  }
  lines.push('');
  lines.push(`Optimization policy: ${report.optimizationPolicy}`);
  lines.push('');
  return { json: canonicalize(report), markdown: lines.join('\n') };
}
