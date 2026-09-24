// Split enforcement (T041). The sealed test split is never inspected before
// the pre-registered final run: test tasks are refused unless the caller
// passes an explicit authorization reason, which is recorded in the report.
import type { EvalSplit, EvalTask } from './types.js';

export interface SplitDecision {
  readonly runnable: EvalTask[];
  readonly refusedTest: EvalTask[];
  readonly testAuthorized: { readonly reason: string; readonly at: string } | null;
  readonly sealed: boolean | null;
}

/**
 * Partition tasks by split. `allowTestReason` authorizes the sealed test
 * split for this run only; the reason is recorded verbatim. An unsealed
 * splits file does not block (tuning-time workflows exist) but is reported.
 */
export function enforceSplits(
  tasks: EvalTask[],
  splitsSealed: boolean | null,
  allowTestReason: string | undefined,
  nowIso: string,
): SplitDecision {
  const runnable: EvalTask[] = [];
  const refusedTest: EvalTask[] = [];
  for (const task of tasks) {
    if (task.split === 'test' && allowTestReason === undefined) {
      refusedTest.push(task);
    } else {
      runnable.push(task);
    }
  }
  return {
    runnable,
    refusedTest,
    testAuthorized: allowTestReason === undefined ? null : { reason: allowTestReason, at: nowIso },
    sealed: splitsSealed,
  };
}

export function ranSplits(tasks: EvalTask[]): EvalSplit[] {
  const seen = new Set<EvalSplit>();
  for (const task of tasks) seen.add(task.split);
  return ['train', 'tune', 'test', 'example'].filter((split) =>
    seen.has(split as EvalSplit),
  ) as EvalSplit[];
}
