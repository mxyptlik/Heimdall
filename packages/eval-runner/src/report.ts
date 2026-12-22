// Canonical report rendering (T041). JSON output has sorted keys and fixed
// field order so keyless replay is byte-identical; the markdown table is the
// human companion. Neither renderer invents data: every cell comes from the
// report record.
import { mkdirSync, writeFileSync } from 'node:fs';
import { nanosToDecimalString, parseDecimalToNanos } from '@heimdall/contracts';
import type { EvalReport } from './types.js';

function sortedKeys(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sortedKeys);
  if (typeof value === 'object' && value !== null) {
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(value as Record<string, unknown>).sort()) {
      out[key] = sortedKeys((value as Record<string, unknown>)[key]);
    }
    return out;
  }
  return value;
}

/** Canonical JSON bytes: sorted keys at every depth, two-space indent, trailing newline. */
export function canonicalJson(value: unknown): string {
  return `${JSON.stringify(sortedKeys(value), null, 2)}\n`;
}

/** Canonical JSON bytes for a report. */
export function renderReportJson(report: EvalReport): string {
  return canonicalJson(report);
}

/** Persist both report files under outDir. Returns the written paths. */
export function writeReportFiles(outDir: string, report: EvalReport): [string, string] {
  mkdirSync(outDir, { recursive: true });
  const jsonPath = `${outDir}/report.json`;
  const mdPath = `${outDir}/report.md`;
  writeFileSync(jsonPath, renderReportJson(report));
  writeFileSync(mdPath, renderReportMarkdown(report));
  return [jsonPath, mdPath];
}

function spendCell(known: Record<string, string>, unknown: number): string {
  const parts = Object.entries(known).map(([currency, amount]) => `${amount} ${currency}`);
  const base = parts.length === 0 ? 'unknown' : parts.join(' + ');
  return unknown > 0 ? `${base} (+${unknown} unknown)` : base;
}

/** Human-readable markdown companion. */
export function renderReportMarkdown(report: EvalReport): string {
  const lines: string[] = [];
  lines.push(`# Evaluation report ${report.runId}`);
  lines.push('');
  lines.push(`- Mode: ${report.mode}; generated at ${report.generatedAt}.`);
  lines.push(
    `- Tasks: ${report.dataset.taskCount} (sha256 ${report.dataset.tasksSha256.slice(0, 16)}…); splits ran: ${report.splits.ran.join(', ') || 'none'}.`,
  );
  lines.push(
    `- Splits sealed: ${String(report.dataset.splitsSealed)}; test authorized: ${report.splits.testSplitAuthorized === null ? 'no' : `yes (${report.splits.testSplitAuthorized.reason})`}.`,
  );
  lines.push(`- ${report.leakage.statement}`);
  if (report.credentials !== null) {
    lines.push(
      `- Live credentials required (names only): ${report.credentials.required.join(', ')}.`,
    );
  }
  if (report.judge !== null) {
    lines.push(
      `- Judge verdicts: ${report.judge.verdicts} from ${report.judge.judges.join(', ')}.`,
    );
  } else {
    lines.push(
      '- Judge verdicts: none supplied; rubric tasks without verdicts are missing, never successes.',
    );
  }
  lines.push('');
  lines.push('## Config aggregates (spend includes failed and abandoned attempts)');
  lines.push('');
  lines.push(
    '| Config | Strategy | Tasks | Done | Failed | Abandoned | Missing | Spend | Cost/success | p50 latency |',
  );
  lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |');
  for (const aggregate of report.aggregates) {
    lines.push(
      `| ${aggregate.configName} | ${aggregate.strategy} | ${aggregate.tasks} | ${aggregate.completed} | ${aggregate.failed} | ${aggregate.abandoned} | ${aggregate.missing} | ${spendCell(aggregate.knownSpend, aggregate.unknownSpendAttempts)} | ${spendCell(aggregate.costPerSuccessfulTask, 0)} | ${aggregate.medianLatencyMs === null ? 'n/a' : `${aggregate.medianLatencyMs}ms`} |`,
    );
  }
  lines.push('');
  lines.push('## Task results');
  lines.push('');
  lines.push('| Task | Config | Status | Outcome | Attempts | Spend |');
  lines.push('| --- | --- | --- | --- | --- | --- |');
  for (const result of report.results) {
    const nanos: Record<string, bigint> = {};
    let unknown = 0;
    for (const attempt of result.attempts) {
      if (attempt.spend === undefined) {
        unknown += 1;
        continue;
      }
      const delta = parseDecimalToNanos(attempt.spend.amount);
      if (delta === undefined) {
        unknown += 1;
        continue;
      }
      nanos[attempt.spend.currency] = (nanos[attempt.spend.currency] ?? 0n) + delta;
    }
    const known: Record<string, string> = {};
    for (const [currency, total] of Object.entries(nanos))
      known[currency] = nanosToDecimalString(total);
    lines.push(
      `| ${result.taskId} | ${result.configName} | ${result.status} | ${result.outcomeLabel ?? '—'} | ${result.attempts.length} | ${spendCell(known, unknown)} |`,
    );
  }
  lines.push('');
  return `${lines.join('\n')}\n`;
}
