// Split-enforcement tests (T041). The sealed test split stays out unless an
// explicit reason authorizes it, and the reason is recorded.
import { describe, expect, it } from 'vitest';
import { enforceSplits, ranSplits } from '../src/splits.js';
import type { EvalTask } from '../src/types.js';

function task(id: string, split: EvalTask['split']): EvalTask {
  return {
    id,
    family: 'chat',
    source: { dataset: 'smoke', license: 'smoke' },
    prompt: `prompt ${id}`,
    success: { type: 'rubric' },
    split,
    sandbox: { needs: 'none', network: false },
  };
}

describe('enforceSplits', () => {
  it('refuses sealed test tasks by default', () => {
    const decision = enforceSplits(
      [task('a', 'tune'), task('b', 'test')],
      true,
      undefined,
      '2026-09-24T00:00:00.000Z',
    );
    expect(decision.runnable.map((kept) => kept.id)).toEqual(['a']);
    expect(decision.refusedTest.map((kept) => kept.id)).toEqual(['b']);
    expect(decision.testAuthorized).toBeNull();
    expect(decision.sealed).toBe(true);
  });

  it('authorizes the test split only with a recorded reason', () => {
    const decision = enforceSplits(
      [task('b', 'test')],
      true,
      'pre-registered final run T045',
      '2026-09-24T00:00:00.000Z',
    );
    expect(decision.runnable.map((kept) => kept.id)).toEqual(['b']);
    expect(decision.refusedTest).toEqual([]);
    expect(decision.testAuthorized).toEqual({
      reason: 'pre-registered final run T045',
      at: '2026-09-24T00:00:00.000Z',
    });
  });

  it('reports unsealed splits without blocking', () => {
    const decision = enforceSplits(
      [task('a', 'tune')],
      false,
      undefined,
      '2026-09-24T00:00:00.000Z',
    );
    expect(decision.runnable).toHaveLength(1);
    expect(decision.sealed).toBe(false);
  });
});

describe('ranSplits', () => {
  it('lists splits in canonical order', () => {
    expect(ranSplits([task('a', 'example'), task('b', 'train'), task('c', 'tune')])).toEqual([
      'train',
      'tune',
      'example',
    ]);
  });
});
