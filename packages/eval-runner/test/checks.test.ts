// Executable-check tests (T041). Real process spawns with cwd isolation,
// scrubbed secrets, kill timeouts, and shell-free argv.
import { existsSync, mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { checkLabel, executeCheck, materializeWorkspace } from '../src/checks.js';
import type { EvalTask } from '../src/types.js';

function task(overrides: Partial<EvalTask> = {}): EvalTask {
  return {
    id: 'smoke-check-01',
    family: 'test-writing',
    source: { dataset: 'smoke', license: 'smoke' },
    prompt: 'Do it.',
    success: { type: 'executable', check: { command: 'node', args: ['check.mjs'], kind: 'tests' } },
    split: 'tune',
    sandbox: { needs: 'node', network: false },
    ...overrides,
  };
}

describe('executeCheck', () => {
  it('passes when the exit code matches and fails otherwise', async () => {
    const passing = task({
      success: {
        type: 'executable',
        check: { command: 'node', args: ['-e', 'process.exit(0)'], kind: 'tests' },
      },
    });
    const ok = await executeCheck(passing, 'output');
    expect(ok).toMatchObject({ ran: true, passed: true });
    if (!ok.ran) return;
    expect(ok.result.exitCode).toBe(0);
    const failing = task({
      success: {
        type: 'executable',
        check: { command: 'node', args: ['-e', 'process.exit(3)'], kind: 'tests', expectExit: 0 },
      },
    });
    const bad = await executeCheck(failing, 'output');
    expect(bad).toMatchObject({ ran: true, passed: false });
  });

  it('kills hung checks at the timeout', async () => {
    const hanging = task({
      success: {
        type: 'executable',
        check: { command: 'node', args: ['-e', 'setTimeout(()=>{},30000)'], timeoutMs: 300 },
      },
    });
    const result = await executeCheck(hanging, 'output');
    expect(result.ran).toBe(true);
    if (!result.ran) return;
    expect(result.passed).toBe(false);
    expect(result.result.timedOut).toBe(true);
  });

  it('never executes networked or rubric tasks', async () => {
    const networked = task({ sandbox: { needs: 'net', network: true } });
    expect(await executeCheck(networked, 'output')).toEqual({
      ran: false,
      reason: 'network-not-permitted',
    });
    const rubric: EvalTask = { ...task(), success: { type: 'rubric' } };
    expect(await executeCheck(rubric, 'output')).toEqual({ ran: false, reason: 'rubric-task' });
  });

  it('scrubs secrets from the check environment', async () => {
    process.env['EVAL_TEST_SECRET'] = 'must-not-leak';
    try {
      const probing = task({
        success: {
          type: 'executable',
          check: {
            command: 'node',
            args: ['-e', 'process.exit(process.env.EVAL_TEST_SECRET === undefined ? 0 : 1)'],
          },
        },
      });
      const result = await executeCheck(probing, 'output');
      expect(result).toMatchObject({ ran: true, passed: true });
    } finally {
      delete process.env['EVAL_TEST_SECRET'];
    }
  });

  it('materializes prompt, output, and harness files', async () => {
    const keep = mkdtempSync(join(tmpdir(), 'eval-keep-'));
    const withFiles = task({
      success: {
        type: 'executable',
        check: {
          command: 'node',
          args: ['check.mjs'],
          files: { 'check.mjs': 'process.exit(0);' },
        },
      },
    });
    const result = await executeCheck(withFiles, 'model says hi', keep);
    expect(result.ran).toBe(true);
    if (!result.ran) return;
    expect(readFileSync(join(result.result.workspace, 'TASK.md'), 'utf8')).toContain('Do it.');
    expect(readFileSync(join(result.result.workspace, 'model-output.txt'), 'utf8')).toBe(
      'model says hi',
    );
    expect(existsSync(join(result.result.workspace, 'check.mjs'))).toBe(true);
  });
});

describe('checkLabel', () => {
  it('maps check kinds to T033 labels', () => {
    expect(checkLabel(task(), true)).toBe('tests_passed');
    expect(checkLabel(task(), false)).toBe('tests_failed');
    const completion = task({
      success: { type: 'executable', check: { command: 'node', kind: 'completion' } },
    });
    expect(checkLabel(completion, true)).toBe('completed');
    expect(checkLabel(completion, false)).toBe('failed');
  });
});
