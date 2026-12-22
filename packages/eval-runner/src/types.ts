// Shared evaluation-runner types (T041). Plain data shapes; validation lives
// in config.ts, execution in runner.ts, rendering in report.ts.
import type {
  ActualModel,
  AttemptId,
  CandidateId,
  DecisionId,
  HeimdallError,
  Money,
  PriceSchedule,
  RevisionId,
  StreamEvent,
  UsageRecord,
} from '@heimdall/contracts';

/** Task families the runner accepts (mirrors task-schema.v1.json). */
export type EvalTaskFamily =
  | 'bug-fix'
  | 'test-writing'
  | 'refactor'
  | 'documentation'
  | 'explanation'
  | 'tool-heavy'
  | 'ambiguous-follow-up'
  | 'chat'
  | 'rag'
  | 'modality-rejection';

/** Split membership (mirrors splits.v1.json). */
export type EvalSplit = 'train' | 'tune' | 'test' | 'example';

/** One evaluation task record (task-schema.v1.json shape, plus runner harness). */
export interface EvalTask {
  readonly id: string;
  readonly family: EvalTaskFamily;
  readonly source: {
    readonly dataset: string;
    readonly repository?: string;
    readonly commit?: string;
    readonly instanceId?: string;
    readonly license: string;
  };
  readonly prompt: string;
  readonly success:
    | { readonly type: 'executable'; readonly tests?: string[]; readonly check?: EvalCheckSpec }
    | { readonly type: 'rubric'; readonly rubricRef?: string };
  readonly split: EvalSplit;
  readonly sandbox: { readonly needs: string; readonly network: boolean };
}

/** Executable check spec: command run in the isolated task workspace. */
export interface EvalCheckSpec {
  /** Executable resolved via PATH. Never a shell string. */
  readonly command: string;
  readonly args?: readonly string[];
  /** Expected process exit code. Defaults to 0. */
  readonly expectExit?: number;
  /** Timeout in ms. Defaults to 30000. */
  readonly timeoutMs?: number;
  /** What a passing check means. Defaults to 'tests'. */
  readonly kind?: 'tests' | 'completion';
  /** Extra files materialized into the workspace before the check runs. */
  readonly files?: Readonly<Record<string, string>>;
}

/** Candidate configuration under comparison. */
export interface EvalCandidateConfig {
  readonly name: string;
  /** Documented selection strategy; recorded verbatim, never verified. */
  readonly strategy: 'strongest' | 'cheapest-eligible' | 'static-rule' | 'baseline';
  readonly candidate: CandidateId;
  /** Why this candidate fills the strategy slot. */
  readonly rationale: string;
}

/** Run-level budgets and stop controls. All optional with safe defaults. */
export interface EvalBudgets {
  /** Stop scheduling new tasks once confirmed+uncertain spend reaches this (USD nanos string). */
  readonly maxSpendTotal?: string;
  /** Abandon a task once its own spend reaches this. */
  readonly maxSpendPerTask?: string;
  /** Attempts per task including the first. Defaults to 2. */
  readonly maxAttemptsPerTask?: number;
  /** Concurrent task executions. Defaults to 2. */
  readonly maxConcurrency?: number;
  /** Whole-run wall deadline in ms. Defaults to 600000. */
  readonly runDeadlineMs?: number;
  /** Per-attempt invoke deadline in ms. Defaults to 60000. */
  readonly attemptDeadlineMs?: number;
}

/** Full run configuration (one JSON file). */
export interface EvalRunConfig {
  /** Stable run identifier; required so replay output is byte-identical. */
  readonly runId: string;
  readonly mode: 'replay' | 'live';
  /** Gateway policy version for every request. */
  readonly policyRef: string;
  readonly tasksFile: string;
  readonly scriptsFile?: string;
  readonly judgeVerdictsFile?: string;
  readonly splitsFile?: string;
  readonly outDir: string;
  readonly candidateConfigs: EvalCandidateConfig[];
  readonly budgets?: EvalBudgets;
  /** Fixed ISO timestamp used for every clock read in replay mode. Required there. */
  readonly fixedNow?: string;
}

/** Judge verdict for one rubric task. */
export interface JudgeVerdict {
  readonly taskId: string;
  readonly verdict: 'pass' | 'fail';
  readonly judge: string;
  readonly judgeVersion: string;
  readonly at: string;
}

/** One scripted attempt in replay mode. */
export interface ReplayAttemptScript {
  readonly route: {
    readonly decisionId: string;
    readonly candidateId: string;
    readonly candidateRevision?: string;
    readonly fallbacks?: string[];
    readonly reasonCodes?: string[];
  };
  readonly events: StreamEvent[];
  /** Deterministic attempt latency in ms. */
  readonly latencyMs: number;
}

/** Replay scripts keyed by `${taskId}::${configName}::attempt${n}` (1-based). */
export interface ReplayScripts {
  readonly catalog: ReplayCatalogRecord[];
  readonly attempts: Record<string, ReplayAttemptScript>;
}

/** Catalog record backing spend math and alias reporting in replay mode. Prices are required: free tiers declare 0.00 explicitly; unknown prices cannot be expressed here (spend stays unknown only when the record itself is absent). */
export interface ReplayCatalogRecord {
  readonly candidateId: string;
  readonly revision?: string;
  readonly providerFamily: string;
  readonly model: string;
  readonly modelRevision?: string;
  readonly prices: PriceSchedule;
}

/** Terminal task states. `abandoned` and `missing` are never successes. */
export type EvalTaskStatus = 'completed' | 'failed' | 'abandoned' | 'missing';

/** One executed attempt. */
export interface AttemptRecord {
  readonly attemptId: AttemptId;
  readonly index: number;
  readonly candidateId: CandidateId;
  readonly candidateRevision?: RevisionId;
  readonly actualModel?: ActualModel;
  readonly actualUnknownReason?: string;
  readonly usage?: UsageRecord;
  readonly spend?: Money;
  readonly spendUnknownReason?: string;
  readonly latencyMs: number;
  readonly finish?: string;
  readonly error?: HeimdallError;
  readonly retried: boolean;
}

/** One task × config result. */
export interface TaskResult {
  readonly taskId: string;
  readonly configName: string;
  readonly status: EvalTaskStatus;
  readonly abandonReason?: string;
  readonly outcomeLabel?: string;
  readonly routeError?: { readonly code: string; readonly message: string };
  readonly attempts: AttemptRecord[];
  readonly decisionId?: DecisionId;
  readonly fallbacks?: CandidateId[];
}

/** Per-config aggregate. Spend includes failed and abandoned attempts. */
export interface ConfigAggregate {
  readonly configName: string;
  readonly strategy: string;
  readonly tasks: number;
  readonly completed: number;
  readonly failed: number;
  readonly abandoned: number;
  readonly missing: number;
  readonly knownSpend: Record<string, string>;
  readonly unknownSpendAttempts: number;
  readonly costPerSuccessfulTask: Record<string, string>;
  readonly medianLatencyMs: number | null;
}

/** Canonical evaluation report. */
export interface EvalReport {
  readonly reportVersion: 'eval-report.v1';
  readonly runId: string;
  readonly mode: 'replay' | 'live';
  readonly generatedAt: string;
  readonly dataset: {
    readonly tasksFile: string;
    readonly tasksSha256: string;
    readonly splitsFile: string | null;
    readonly splitsSealed: boolean | null;
    readonly scriptsFile: string | null;
    readonly taskCount: number;
  };
  readonly splits: {
    readonly ran: EvalSplit[];
    readonly testSplitAuthorized: { readonly reason: string; readonly at: string } | null;
  };
  readonly candidates: {
    readonly name: string;
    readonly strategy: string;
    readonly candidate: string;
    readonly rationale: string;
    readonly catalogRevision: string | null;
    readonly modelAlias: string | null;
    readonly revisionKnown: boolean;
  }[];
  readonly budgets: {
    readonly maxSpendTotal: string | null;
    readonly maxSpendPerTask: string | null;
    readonly maxAttemptsPerTask: number;
    readonly maxConcurrency: number;
  };
  readonly credentials: { readonly required: string[] } | null;
  readonly judge: { readonly verdicts: number; readonly judges: string[] } | null;
  readonly results: TaskResult[];
  readonly aggregates: ConfigAggregate[];
  readonly leakage: {
    readonly testSplitRan: boolean;
    readonly statement: string;
  };
}
