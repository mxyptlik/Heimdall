// Replay acceptance tests (T041). The committed smoke fixtures run twice
// with byte-identical reports, and every aggregate below was hand-computed
// from evaluation/runs/scripts.json:
//
// Prices: cand1 in $1/M + out $2/M; cand2 in $0.50/M + out $1/M.
//   strongest (cand1): pass $0.002 done; fail $0.002 failed; rubric-pass
//     $0.0002 done; rubric-missing $0.0002 missing  => $0.0044, 2 done.
//   cheapest (cand2): pass a1 error + a2 $0.00125 done; fail error failed;
//     rubric-pass $0.0001 done; rubric-missing $0.0001 missing
//     => $0.00145 known, 2 unknown, 2 done.
//   baseline (cand1): pass $0.0015 done; fail $0.0012 failed; rubric-pass
//     $0.0002 done; rubric-missing $0.0002 missing => $0.0031, 2 done.
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { beforeAll, describe, expect, it } from 'vitest';
import { loadInputs } from '../src/config.js';
import { renderReportJson, writeReportFiles } from '../src/report.js';
import { runEvaluation } from '../src/runner.js';
import type { EvalReport } from '../src/types.js';
import type { LoadedInputs } from '../src/config.js';

const RUNS = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evaluation',
  'runs',
);

async function smokeRun(outDir?: string) {
  const loaded = loadInputs(join(RUNS, 'replay-smoke-config.json'));
  if (!loaded.ok) throw new Error(`smoke config invalid: ${loaded.error.reason}`);
  const dir = outDir ?? mkdtempSync(join(tmpdir(), 'eval-replay-'));
  const report = await runEvaluation(
    { ...loaded.value, config: { ...loaded.value.config, outDir: dir } },
    {},
  );
  return { report, dir, loaded: loaded.value };
}

function aggregate(report: { aggregates: { configName: string }[] }, name: string) {
  const found = report.aggregates.find((row) => row.configName === name);
  if (found === undefined) throw new Error(`missing aggregate ${name}`);
  return found;
}

let shared: { report: EvalReport; loaded: LoadedInputs } | undefined;

beforeAll(async () => {
  shared = await smokeRun();
}, 120000);

function sharedReport(): EvalReport {
  if (shared === undefined) throw new Error('shared smoke run missing');
  return shared.report;
}

describe('replay determinism', () => {
  it('reproduces byte-identical reports across runs', async () => {
    const first = await smokeRun();
    const second = await smokeRun();
    expect(renderReportJson(second.report)).toBe(renderReportJson(first.report));
    const [jsonPath] = writeReportFiles(first.dir, first.report);
    expect(readFileSync(jsonPath, 'utf8')).toBe(renderReportJson(first.report));
  }, 120000);

  it('pins the clock and dataset identity', async () => {
    const report = sharedReport();
    const loaded = shared?.loaded as LoadedInputs;
    expect(report.generatedAt).toBe('2026-09-24T00:00:00.000Z');
    expect(report.dataset.tasksSha256).toBe(
      createHash('sha256').update(readFileSync(loaded.config.tasksFile)).digest('hex'),
    );
    expect(report.dataset.splitsSealed).toBe(true);
    expect(report.leakage.testSplitRan).toBe(false);
    expect(report.splits.testSplitAuthorized).toBeNull();
    expect(report.credentials).toBeNull();
  });
});

describe('smoke aggregates', () => {
  it('totals strongest spend including the failed attempt', async () => {
    const report = sharedReport();
    const strongest = aggregate(report, 'strongest');
    expect(strongest).toMatchObject({
      tasks: 4,
      completed: 2,
      failed: 1,
      abandoned: 0,
      missing: 1,
      knownSpend: { USD: '0.0044' },
      unknownSpendAttempts: 0,
      costPerSuccessfulTask: { USD: '0.0022' },
      medianLatencyMs: 110,
    });
  });

  it('totals cheapest spend with retried and failed attempts visible', async () => {
    const report = sharedReport();
    const cheapest = aggregate(report, 'cheapest');
    expect(cheapest).toMatchObject({
      tasks: 4,
      completed: 2,
      failed: 1,
      missing: 1,
      knownSpend: { USD: '0.00145' },
      unknownSpendAttempts: 2,
      costPerSuccessfulTask: { USD: '0.000725' },
      medianLatencyMs: 70,
    });
    const retried = report.results.find(
      (row) => row.taskId === 'smoke-tests-pass' && row.configName === 'cheapest',
    );
    expect(retried?.attempts).toHaveLength(2);
    expect(retried?.attempts[0]).toMatchObject({
      retried: false,
      error: { code: 'PROVIDER_UNAVAILABLE' },
    });
    expect(retried?.attempts[1]).toMatchObject({ retried: true, finish: 'completed' });
    expect(retried?.status).toBe('completed');
    expect(retried?.outcomeLabel).toBe('tests_passed');
  });

  it('totals baseline spend', async () => {
    const report = sharedReport();
    expect(aggregate(report, 'baseline')).toMatchObject({
      tasks: 4,
      completed: 2,
      failed: 1,
      missing: 1,
      knownSpend: { USD: '0.0062' },
      unknownSpendAttempts: 0,
      costPerSuccessfulTask: { USD: '0.0031' },
      medianLatencyMs: 90,
    });
  });

  it('never counts missing rubric tasks as successes', async () => {
    const report = sharedReport();
    for (const row of report.results.filter((kept) => kept.taskId === 'smoke-rubric-missing')) {
      expect(row.status).toBe('missing');
      expect(row.outcomeLabel).toBeUndefined();
      expect(row.attempts).toHaveLength(1);
    }
    const passed = report.results.find(
      (row) => row.taskId === 'smoke-rubric-pass' && row.configName === 'strongest',
    );
    expect(passed).toMatchObject({ status: 'completed', outcomeLabel: 'completed' });
  });

  it('records fallbacks, revisions, aliases, and uncertainty', async () => {
    const report = sharedReport();
    const strongest = report.results.find(
      (row) => row.taskId === 'smoke-tests-pass' && row.configName === 'strongest',
    );
    expect(strongest?.fallbacks).toEqual(['cand_eval00000002']);
    expect(strongest?.decisionId).toBe('dec_evalt0004c01');
    expect(strongest?.attempts[0]?.candidateRevision).toBe('rev_eval000001');
    expect(strongest?.attempts[0]?.actualUnknownReason).toBe('not-reported-by-transport');
    const candidates = new Map(report.candidates.map((candidate) => [candidate.name, candidate]));
    expect(candidates.get('strongest')).toMatchObject({
      modelAlias: 'stub-strong',
      revisionKnown: true,
      catalogRevision: 'rev_eval000001',
    });
    expect(candidates.get('cheapest')).toMatchObject({
      modelAlias: 'stub-cheap',
      revisionKnown: false,
    });
    expect(candidates.get('baseline')).toMatchObject({
      modelAlias: 'stub-baseline',
      revisionKnown: true,
      catalogRevision: 'rev_eval000001',
    });
    expect(report.judge).toEqual({ verdicts: 1, judges: ['smoke-human@v1'] });
  });

  it('orders results deterministically by task then config', async () => {
    const report = sharedReport();
    const keys = report.results.map((row) => `${row.taskId}::${row.configName}`);
    expect(keys).toEqual([...keys].sort());
  });
});
