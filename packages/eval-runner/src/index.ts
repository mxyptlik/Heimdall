// @heimdall/eval-runner entrypoint (T041). Re-exports the runner surface;
// the CLI lives in cli.ts and is exposed via the heimdall-eval bin.
export { loadInputs } from './config.js';
export type { ConfigError, LoadedInputs, SplitsFile } from './config.js';
export { enforceSplits, ranSplits } from './splits.js';
export { addSpend, atOrAbove, divideTotals, renderTotals, spendForUsage } from './money.js';
export type { SpendResult } from './money.js';
export { executeCheck, materializeWorkspace, runCheck, checkLabel } from './checks.js';
export type { CheckOutcome, CheckResult } from './checks.js';
export { createStubGateway } from './stub.js';
export type { StubCall, StubGateway } from './stub.js';
export { runEvaluation } from './runner.js';
export type { RunnerOptions } from './runner.js';
export { renderReportJson, renderReportMarkdown, writeReportFiles } from './report.js';
export { parseArgs, resolveLiveCreds } from './cli.js';
export type {
  AttemptRecord,
  ConfigAggregate,
  EvalBudgets,
  EvalCandidateConfig,
  EvalCheckSpec,
  EvalReport,
  EvalRunConfig,
  EvalSplit,
  EvalTask,
  EvalTaskFamily,
  EvalTaskStatus,
  JudgeVerdict,
  ReplayAttemptScript,
  ReplayCatalogRecord,
  ReplayScripts,
  TaskResult,
} from './types.js';
