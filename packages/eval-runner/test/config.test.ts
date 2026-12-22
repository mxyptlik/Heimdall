// Config-loading tests (T041). Every rejection names file, field, and reason.
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { loadInputs } from '../src/config.js';

function taskFile(tasks: unknown[]): string {
  const dir = mkdtempSync(join(tmpdir(), 'eval-config-'));
  const path = join(dir, 'tasks.json');
  writeFileSync(path, JSON.stringify({ tasks }));
  return path;
}

function validTask(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: 'smoke-task-01',
    family: 'chat',
    source: { dataset: 'smoke', license: 'smoke' },
    prompt: 'Say hello.',
    success: { type: 'rubric' },
    split: 'tune',
    sandbox: { needs: 'none', network: false },
    ...overrides,
  };
}

function configFile(config: Record<string, unknown>): string {
  const dir = mkdtempSync(join(tmpdir(), 'eval-config-'));
  const path = join(dir, 'run.json');
  writeFileSync(path, JSON.stringify(config));
  return path;
}

function validConfig(
  tasksPath: string,
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    runId: 'smoke-run-001',
    mode: 'replay',
    policyRef: 'pol_eval000001',
    tasksFile: tasksPath,
    outDir: 'out',
    candidateConfigs: [
      {
        name: 'strongest',
        strategy: 'strongest',
        candidate: 'cand_eval00000001',
        rationale: 'best measured',
      },
    ],
    fixedNow: '2026-09-24T00:00:00.000Z',
    ...overrides,
  };
}

describe('loadInputs', () => {
  it('loads a valid replay run', () => {
    const loaded = loadInputs(configFile(validConfig(taskFile([validTask()]))));
    expect(loaded.ok).toBe(true);
    if (!loaded.ok) return;
    expect(loaded.value.tasks).toHaveLength(1);
    expect(loaded.value.config.runId).toBe('smoke-run-001');
    expect(loaded.value.tasksSha256).toMatch(/^[0-9a-f]{64}$/);
  });

  it.each([
    ['runId', { runId: '' }, 'runId'],
    ['mode', { mode: 'sometimes' }, 'mode'],
    ['fixedNow', { fixedNow: 'not-a-date' }, 'fixedNow'],
    ['policyRef', { policyRef: 'pol-nope' }, 'policyRef'],
    ['candidateConfigs', { candidateConfigs: [] }, 'candidateConfigs'],
  ])('rejects %s', (_label, override, field) => {
    const loaded = loadInputs(configFile(validConfig(taskFile([validTask()]), override)));
    expect(loaded.ok).toBe(false);
    if (loaded.ok) return;
    expect(loaded.error.field).toBe(field);
  });

  it('rejects duplicate config names and bad candidates', () => {
    const dup = loadInputs(
      configFile(
        validConfig(taskFile([validTask()]), {
          candidateConfigs: [
            { name: 'a', strategy: 'strongest', candidate: 'cand_eval00000001', rationale: 'x' },
            { name: 'a', strategy: 'baseline', candidate: 'cand_eval00000002', rationale: 'y' },
          ],
        }),
      ),
    );
    expect(dup.ok).toBe(false);
    const badCandidate = loadInputs(
      configFile(
        validConfig(taskFile([validTask()]), {
          candidateConfigs: [
            { name: 'a', strategy: 'strongest', candidate: 'gpt-4', rationale: 'x' },
          ],
        }),
      ),
    );
    expect(badCandidate.ok).toBe(false);
  });

  it.each([
    ['family', { family: 'poetry' }, 'family'],
    ['split', { split: 'everywhere' }, 'split'],
    ['prompt', { prompt: '' }, 'prompt'],
    ['license', { source: { dataset: 'smoke', license: '' } }, 'source'],
  ])('rejects bad task %s', (_label, override, field) => {
    const loaded = loadInputs(configFile(validConfig(taskFile([validTask(override)]))));
    expect(loaded.ok).toBe(false);
    if (loaded.ok) return;
    expect(loaded.error.field).toContain(field);
  });

  it('rejects duplicate task ids and unsafe check files', () => {
    const dup = loadInputs(configFile(validConfig(taskFile([validTask(), validTask()]))));
    expect(dup.ok).toBe(false);
    const unsafe = loadInputs(
      configFile(
        validConfig(
          taskFile([
            validTask({
              success: {
                type: 'executable',
                check: { command: 'node', files: { '../escape.mjs': 'x' } },
              },
            }),
          ]),
        ),
      ),
    );
    expect(unsafe.ok).toBe(false);
  });

  it('rejects verdicts for unknown tasks and malformed budgets', () => {
    const dir = mkdtempSync(join(tmpdir(), 'eval-config-'));
    const verdictsPath = join(dir, 'verdicts.json');
    writeFileSync(
      verdictsPath,
      JSON.stringify({
        verdicts: [{ taskId: 'nope', verdict: 'pass', judge: 'j', judgeVersion: 'v' }],
      }),
    );
    const unknown = loadInputs(
      configFile(validConfig(taskFile([validTask()]), { judgeVerdictsFile: verdictsPath })),
    );
    expect(unknown.ok).toBe(false);
    const badBudget = loadInputs(
      configFile(validConfig(taskFile([validTask()]), { budgets: { maxSpendTotal: 'lots' } })),
    );
    expect(badBudget.ok).toBe(false);
  });

  it('rejects malformed scripts and splits files', () => {
    const dir = mkdtempSync(join(tmpdir(), 'eval-config-'));
    const scriptsPath = join(dir, 'scripts.json');
    writeFileSync(scriptsPath, JSON.stringify({ catalog: [] }));
    const badScripts = loadInputs(
      configFile(validConfig(taskFile([validTask()]), { scriptsFile: scriptsPath })),
    );
    expect(badScripts.ok).toBe(false);
    const splitsPath = join(dir, 'splits.json');
    writeFileSync(splitsPath, JSON.stringify({ sealed: 'yes' }));
    const badSplits = loadInputs(
      configFile(validConfig(taskFile([validTask()]), { splitsFile: splitsPath })),
    );
    expect(badSplits.ok).toBe(false);
  });

  it('reports unreadable files instead of throwing', () => {
    const loaded = loadInputs(join(tmpdir(), 'eval-config-missing', 'run.json'));
    expect(loaded.ok).toBe(false);
  });
});
