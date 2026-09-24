// Budget, retry, and failure accounting tests (T041). Inline fixtures keep
// each ceiling hand-checkable; maxConcurrency 1 makes stop decisions
// deterministic (ceilings are checked at schedule time).
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { loadInputs } from '../src/config.js';
import { runEvaluation } from '../src/runner.js';

function taskFile(tasks: unknown[]): string {
  const dir = mkdtempSync(join(tmpdir(), 'eval-budget-'));
  const path = join(dir, 'tasks.json');
  writeFileSync(path, JSON.stringify({ tasks }));
  return path;
}

function task(id: string, text: string): unknown {
  return {
    id,
    family: 'chat',
    source: { dataset: 'smoke', license: 'smoke' },
    prompt: text,
    success: { type: 'rubric' },
    split: 'tune',
    sandbox: { needs: 'none', network: false },
  };
}

function scriptsFile(scripts: Record<string, unknown>): string {
  const dir = mkdtempSync(join(tmpdir(), 'eval-budget-'));
  const path = join(dir, 'scripts.json');
  writeFileSync(
    path,
    JSON.stringify({
      catalog: [
        {
          candidateId: 'cand_eval00000001',
          providerFamily: 'stub-a',
          model: 'stub-strong',
          prices: {
            effectiveAt: '2026-09-24T00:00:00Z',
            input: { currency: 'USD', perMillionUnits: '1.00' },
            output: { currency: 'USD', perMillionUnits: '2.00' },
          },
        },
      ],
      attempts: scripts,
    }),
  );
  return path;
}

function textAttempt(
  decision: string,
  attempt: string,
  delta: string,
  input: number,
  output: number,
  latency: number,
): unknown {
  return {
    route: {
      decisionId: decision,
      candidateId: 'cand_eval00000001',
      reasonCodes: ['model_pinned'],
    },
    events: [
      { attempt, seq: 0, kind: 'text', delta },
      { attempt, seq: 1, kind: 'usage', usage: { inputTokens: input, outputTokens: output } },
      { attempt, seq: 2, kind: 'finish', reason: 'completed' },
    ],
    latencyMs: latency,
  };
}

function errorAttempt(decision: string, attempt: string, retryable: boolean): unknown {
  return {
    route: {
      decisionId: decision,
      candidateId: 'cand_eval00000001',
      reasonCodes: ['model_pinned'],
    },
    events: [
      {
        attempt,
        seq: 0,
        kind: 'error',
        error: { code: 'PROVIDER_UNAVAILABLE', message: 'down', retryable },
      },
    ],
    latencyMs: 10,
  };
}

function config(tasksPath: string, scriptsPath: string, budgets: Record<string, unknown>): string {
  const dir = mkdtempSync(join(tmpdir(), 'eval-budget-'));
  const path = join(dir, 'run.json');
  writeFileSync(
    path,
    JSON.stringify({
      runId: 'budget-run-001',
      mode: 'replay',
      policyRef: 'pol_eval000001',
      tasksFile: tasksPath,
      scriptsFile: scriptsPath,
      outDir: join(dir, 'out'),
      candidateConfigs: [
        { name: 'only', strategy: 'baseline', candidate: 'cand_eval00000001', rationale: 'x' },
      ],
      budgets,
      fixedNow: '2026-09-24T00:00:00.000Z',
    }),
  );
  return path;
}

async function runCase(
  tasks: unknown[],
  scripts: Record<string, unknown>,
  budgets: Record<string, unknown>,
) {
  const loaded = loadInputs(config(taskFile(tasks), scriptsFile(scripts), budgets));
  if (!loaded.ok) throw new Error(`invalid fixture: ${loaded.error.reason}`);
  return runEvaluation(
    {
      ...loaded.value,
      config: { ...loaded.value.config, outDir: mkdtempSync(join(tmpdir(), 'eval-out-')) },
    },
    {},
  );
}

describe('spend ceilings', () => {
  it('abandons later tasks at the total ceiling with spend retained', async () => {
    // Each attempt costs $0.002 (1000 in @ $1/M + 500 out @ $2/M).
    const scripts = {
      'aa-task::only::attempt1': textAttempt(
        'dec_evalaa000001',
        'att_t0001c01a1',
        'one',
        1000,
        500,
        50,
      ),
      'bb-task::only::attempt1': textAttempt(
        'dec_evalbb000001',
        'att_t0002c01a1',
        'two',
        1000,
        500,
        50,
      ),
    };
    const report = await runCase([task('aa-task', 'First.'), task('bb-task', 'Second.')], scripts, {
      maxSpendTotal: '0.002',
      maxConcurrency: 1,
    });
    const first = report.results.find((row) => row.taskId === 'aa-task');
    const second = report.results.find((row) => row.taskId === 'bb-task');
    // Rubric tasks without verdicts are missing, but the first pair still spent.
    expect(first?.attempts).toHaveLength(1);
    expect(second?.status).toBe('abandoned');
    expect(second?.abandonReason).toBe('max-spend-total');
    expect(second?.attempts).toHaveLength(0);
    expect(report.aggregates[0]).toMatchObject({
      knownSpend: { USD: '0.002' },
      abandoned: 1,
      missing: 1,
    });
  });

  it('abandons a task at its own ceiling mid-retry', async () => {
    const scripts = {
      'aa-task::only::attempt1': {
        route: {
          decisionId: 'dec_evalaa000001',
          candidateId: 'cand_eval00000001',
          reasonCodes: ['model_pinned'],
        },
        events: [
          {
            attempt: 'att_t0001c01a1',
            seq: 0,
            kind: 'usage',
            usage: { inputTokens: 1000, outputTokens: 500 },
          },
          {
            attempt: 'att_t0001c01a1',
            seq: 1,
            kind: 'error',
            error: { code: 'PROVIDER_UNAVAILABLE', message: 'down', retryable: true },
          },
        ],
        latencyMs: 50,
      },
      'aa-task::only::attempt2': textAttempt(
        'dec_evalaa000001',
        'att_t0001c01a2',
        'two',
        1000,
        500,
        50,
      ),
    };
    const report = await runCase([task('aa-task', 'First.')], scripts, {
      maxSpendPerTask: '0.002',
      maxConcurrency: 1,
    });
    const row = report.results[0];
    expect(row?.status).toBe('abandoned');
    expect(row?.abandonReason).toBe('max-spend-per-task');
    expect(row?.attempts).toHaveLength(1);
    expect(report.aggregates[0]).toMatchObject({ knownSpend: { USD: '0.002' } });
  });
});

describe('attempt bounds and route failures', () => {
  it('tries once on non-retryable errors and twice on retryable ones', async () => {
    const scripts = {
      'aa-task::only::attempt1': errorAttempt('dec_evalaa000001', 'att_t0001c01a1', false),
      'bb-task::only::attempt1': errorAttempt('dec_evalbb000001', 'att_t0002c01a1', true),
      'bb-task::only::attempt2': errorAttempt('dec_evalbb000001', 'att_t0002c01a2', true),
    };
    const report = await runCase([task('aa-task', 'First.'), task('bb-task', 'Second.')], scripts, {
      maxConcurrency: 1,
    });
    expect(report.results.find((row) => row.taskId === 'aa-task')?.attempts).toHaveLength(1);
    const retrying = report.results.find((row) => row.taskId === 'bb-task');
    expect(retrying?.attempts).toHaveLength(2);
    expect(retrying?.attempts.map((attempt) => attempt.retried)).toEqual([false, true]);
    expect(retrying?.status).toBe('failed');
  });

  it('records route refusal as a failed task with no attempts', async () => {
    const report = await runCase([task('aa-task', 'Unscripted.')], {}, { maxConcurrency: 1 });
    const row = report.results[0];
    expect(row?.status).toBe('failed');
    expect(row?.routeError?.code).toBe('INVALID_REQUEST');
    expect(row?.attempts).toHaveLength(0);
  });

  it('abandons everything past a blown run deadline', async () => {
    const scripts = {
      'aa-task::only::attempt1': textAttempt(
        'dec_evalaa000001',
        'att_t0001c01a1',
        'one',
        10,
        10,
        5,
      ),
    };
    const loaded = loadInputs(
      config(taskFile([task('aa-task', 'First.')]), scriptsFile(scripts), { maxConcurrency: 1 }),
    );
    if (!loaded.ok) throw new Error('invalid fixture');
    // A clock that advances past the deadline between the runner's own reads.
    let ticks = 0;
    const report = await runEvaluation(
      {
        ...loaded.value,
        config: { ...loaded.value.config, outDir: mkdtempSync(join(tmpdir(), 'eval-out-')) },
      },
      { now: () => (ticks += 1) * 1_000_000_000_000 },
    );
    expect(report.results[0]?.status).toBe('abandoned');
    expect(report.results[0]?.abandonReason).toBe('run-deadline');
  });
});
