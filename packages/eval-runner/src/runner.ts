// Evaluation orchestration (T041). Runs every task × candidate-config pair
// through route + invoke attempts with budgets, stop controls, workspace
// isolation, and success checks; records everything, invents nothing.
//
// Modes share one code path: live mode talks to the real gateway through the
// SDK, replay mode talks to the stub gateway through the same client. Clocks
// are injected (fixed in replay for byte-identical reports).
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import {
  type ApplicationProfile,
  type AttemptId,
  type HeimdallError,
  type RouteRequest,
  type StreamEvent,
  type UsageRecord,
} from '@heimdall/contracts';
import { HeimdallClient } from '@heimdall/sdk';
import { checkLabel, executeCheck } from './checks.js';
import type { LoadedInputs } from './config.js';
import { addSpend, atOrAbove, divideTotals, renderTotals, spendForUsage } from './money.js';
import { enforceSplits, ranSplits } from './splits.js';
import { createStubGateway } from './stub.js';
import type {
  AttemptRecord,
  EvalCandidateConfig,
  EvalReport,
  EvalTask,
  EvalTaskFamily,
  EvalTaskStatus,
  TaskResult,
} from './types.js';

export interface RunnerOptions {
  /** Explicit test-split authorization reason. Absent means test tasks are refused. */
  readonly allowTestReason?: string;
  /** Milliseconds source. Fixed in replay, wall clock in live. */
  readonly now?: () => number;
  /** Live gateway credentials, already validated by the CLI. Absent in replay. */
  readonly live?: { readonly baseUrl: string; readonly apiKey: string };
}

interface PriceEntry {
  readonly prices: import('@heimdall/contracts').PriceSchedule;
  readonly alias: string;
  readonly modelRevision?: string;
  readonly revision?: string;
}

interface PriceIndex {
  readonly byCandidate: Map<string, PriceEntry>;
  readonly catalogRevision: string | null;
}

function profileFor(family: EvalTaskFamily): ApplicationProfile {
  if (family === 'chat') return 'chat';
  if (family === 'rag') return 'rag';
  return 'coding-agent';
}

function pad(n: number, width: number): string {
  return String(n).padStart(width, '0');
}

/** Deterministic attempt id: att_t<taskSeq>c<configSeq>a<attempt>. */
function attemptId(taskSeq: number, configSeq: number, attempt: number): AttemptId {
  return `att_t${pad(taskSeq, 4)}c${pad(configSeq, 2)}a${attempt}` as AttemptId;
}

function terminalOf(events: StreamEvent[]): { finish?: string; error?: HeimdallError } {
  for (const event of events) {
    if (event.kind === 'finish') return { finish: event.reason };
    if (event.kind === 'error') return { error: event.error };
  }
  return {};
}

function lastUsage(events: StreamEvent[]): UsageRecord | undefined {
  let found: UsageRecord | undefined;
  for (const event of events) {
    if (event.kind === 'usage') found = event.usage;
    else if (event.kind === 'finish' && event.usage !== undefined) found = event.usage;
  }
  return found;
}

function modelOutputOf(events: StreamEvent[]): string {
  return events
    .filter((event) => event.kind === 'text')
    .map((event) => (event.kind === 'text' ? event.delta : ''))
    .join('');
}

export async function runEvaluation(
  inputs: LoadedInputs,
  options: RunnerOptions,
): Promise<EvalReport> {
  const { config, tasks, scripts, verdicts, splits } = inputs;
  if (config.mode === 'replay' && scripts === null) {
    throw new Error('replay mode requires scriptsFile: stimulus must be scripted, never invented');
  }
  const fixedNow = config.fixedNow === undefined ? undefined : Date.parse(config.fixedNow);
  const now = options.now ?? (fixedNow === undefined ? () => Date.now() : () => fixedNow);
  const generatedAt = new Date(now()).toISOString();
  const maxAttempts = config.budgets?.maxAttemptsPerTask ?? 2;
  const maxConcurrency = config.budgets?.maxConcurrency ?? 2;
  const runDeadlineMs = config.budgets?.runDeadlineMs ?? 600000;
  const attemptDeadlineMs = config.budgets?.attemptDeadlineMs ?? 60000;
  const deadlineAt = now() + runDeadlineMs;

  let client: HeimdallClient;
  if (options.live !== undefined) {
    client = new HeimdallClient({ baseUrl: options.live.baseUrl, apiKey: options.live.apiKey });
  } else {
    const gateway = createStubGateway(scripts ?? { catalog: [], attempts: {} });
    for (const task of tasks) gateway.registerTask(task.prompt, task.id);
    for (const candidate of config.candidateConfigs)
      gateway.registerConfig(candidate.candidate, candidate.name);
    client = new HeimdallClient({
      baseUrl: 'http://eval-replay.invalid',
      apiKey: 'replay',
      fetch: gateway.fetch,
    });
  }

  const splitDecision = enforceSplits(
    tasks,
    splits?.sealed ?? null,
    options.allowTestReason,
    generatedAt,
  );
  if (splitDecision.refusedTest.length > 0 && splitDecision.testAuthorized === null) {
    const ids = splitDecision.refusedTest.map((task) => task.id).join(', ');
    throw new Error(
      `refusing sealed test-split tasks without --allow-test: ${ids} (the test split is never inspected before the pre-registered final run)`,
    );
  }

  const catalog = await loadCatalog(client);
  const verdictsByTask = new Map(verdicts.map((verdict) => [verdict.taskId, verdict]));
  const prompts = new Map<string, string>();
  for (const task of tasks) {
    const prior = prompts.get(task.prompt);
    if (prior !== undefined && prior !== task.id) {
      throw new Error(
        `duplicate task prompt shared by ${prior} and ${task.id}: replay script lookup would be ambiguous`,
      );
    }
    prompts.set(task.prompt, task.id);
  }

  const orderedTasks = [...splitDecision.runnable].sort((a, b) => (a.id < b.id ? -1 : 1));
  const taskSeq = new Map(orderedTasks.map((task, index) => [task.id, index + 1]));
  const configSeq = new Map(
    config.candidateConfigs.map((candidate, index) => [candidate.name, index + 1]),
  );
  const pairs: { task: EvalTask; candidate: EvalCandidateConfig }[] = [];
  for (const task of orderedTasks) {
    for (const candidate of config.candidateConfigs) pairs.push({ task, candidate });
  }

  const totals: Record<string, bigint> = {};
  let unknownSpendAttempts = 0;
  const recordSpend = (attempt: AttemptRecord): void => {
    if (attempt.spend === undefined) {
      unknownSpendAttempts += 1;
      return;
    }
    if (addSpend(totals, { spend: attempt.spend }).unknown) unknownSpendAttempts += 1;
  };
  const overTotalCeiling = (): boolean => {
    if (config.budgets?.maxSpendTotal === undefined) return false;
    const ceiling = config.budgets.maxSpendTotal;
    return Object.values(totals).some((total) => atOrAbove(total, ceiling) === true);
  };
  mkdirSync(config.outDir, { recursive: true });
  const workspacesDir = join(config.outDir, 'workspaces');
  mkdirSync(workspacesDir, { recursive: true });

  const results: TaskResult[] = [];
  const runPair = async (task: EvalTask, candidate: EvalCandidateConfig): Promise<TaskResult> => {
    if (now() >= deadlineAt) {
      return {
        taskId: task.id,
        configName: candidate.name,
        status: 'abandoned',
        abandonReason: 'run-deadline',
        attempts: [],
      };
    }
    if (overTotalCeiling()) {
      return {
        taskId: task.id,
        configName: candidate.name,
        status: 'abandoned',
        abandonReason: 'max-spend-total',
        attempts: [],
      };
    }
    const result = await runTask(client, {
      task,
      taskSeq: taskSeq.get(task.id) ?? 0,
      candidate,
      configSeq: configSeq.get(candidate.name) ?? 0,
      policyRef: config.policyRef,
      maxAttempts,
      attemptDeadlineMs,
      maxSpendPerTask: config.budgets?.maxSpendPerTask,
      catalog,
      verdict: verdictsByTask.get(task.id),
      scripts,
      mode: config.mode,
      now,
      workspacesDir,
    });
    for (const attempt of result.attempts) recordSpend(attempt);
    return result;
  };

  // Bounded worker pool; results re-sorted for order-independent reports.
  const queue = [...pairs];
  const lanes = Math.max(1, Math.min(maxConcurrency, queue.length));
  const workers: Promise<void>[] = [];
  for (let lane = 0; lane < lanes; lane += 1) {
    workers.push(
      (async () => {
        while (queue.length > 0) {
          const pair = queue.shift();
          if (pair === undefined) return;
          results.push(await runPair(pair.task, pair.candidate));
        }
      })(),
    );
  }
  await Promise.all(workers);
  results.sort((a, b) =>
    a.taskId === b.taskId ? (a.configName < b.configName ? -1 : 1) : a.taskId < b.taskId ? -1 : 1,
  );

  return buildReport({
    config,
    inputs,
    splitDecision,
    catalog,
    results,
    totals,
    unknownSpendAttempts,
    generatedAt,
    live: options.live,
  });
}

interface PairInputs {
  readonly task: EvalTask;
  readonly taskSeq: number;
  readonly candidate: EvalCandidateConfig;
  readonly configSeq: number;
  readonly policyRef: string;
  readonly maxAttempts: number;
  readonly attemptDeadlineMs: number;
  readonly maxSpendPerTask: string | undefined;
  readonly catalog: PriceIndex;
  readonly verdict: { verdict: 'pass' | 'fail'; judge: string; judgeVersion: string } | undefined;
  readonly scripts: LoadedInputs['scripts'];
  readonly mode: 'replay' | 'live';
  readonly now: () => number;
  readonly workspacesDir: string;
}

function taskTotals(attempts: AttemptRecord[]): Record<string, bigint> {
  const totals: Record<string, bigint> = {};
  for (const attempt of attempts) {
    if (attempt.spend !== undefined) addSpend(totals, { spend: attempt.spend });
  }
  return totals;
}

function overTaskCeiling(attempts: AttemptRecord[], ceiling: string | undefined): boolean {
  if (ceiling === undefined) return false;
  return Object.values(taskTotals(attempts)).some((total) => atOrAbove(total, ceiling) === true);
}

async function runTask(client: HeimdallClient, inputs: PairInputs): Promise<TaskResult> {
  const { task, candidate } = inputs;
  const request: RouteRequest = {
    applicationProfile: profileFor(task.family),
    policyRef: inputs.policyRef as RouteRequest['policyRef'],
    messages: [{ role: 'user', content: [{ type: 'text', text: task.prompt }] }],
    toolSelection: { enabled: false },
    modelPin: { candidate: candidate.candidate, allowFallback: false },
    deadlineMs: inputs.attemptDeadlineMs,
  };
  const routed = await client.route(request);
  if (!routed.ok) {
    return {
      taskId: task.id,
      configName: candidate.name,
      status: 'failed',
      routeError: { code: routed.error.code, message: routed.error.message },
      attempts: [],
    };
  }
  const attempts: AttemptRecord[] = [];
  let outcome: { status: EvalTaskStatus; label?: string; abandonReason?: string } = {
    status: 'failed',
  };
  for (let n = 1; n <= inputs.maxAttempts; n += 1) {
    if (overTaskCeiling(attempts, inputs.maxSpendPerTask)) {
      outcome = { status: 'abandoned', abandonReason: 'max-spend-per-task' };
      break;
    }
    const { record, events } = await runAttempt(client, inputs, request, n);
    attempts.push(record);
    if (record.error !== undefined) {
      if (record.error.retryable && n < inputs.maxAttempts) continue;
      outcome = { status: 'failed' };
      break;
    }
    outcome = await decideTask(inputs, task, modelOutputOf(events));
    break;
  }
  return {
    taskId: task.id,
    configName: candidate.name,
    status: outcome.status,
    ...(outcome.abandonReason === undefined ? {} : { abandonReason: outcome.abandonReason }),
    ...(outcome.label === undefined ? {} : { outcomeLabel: outcome.label }),
    attempts,
    decisionId: routed.value.decisionId,
    fallbacks: [...routed.value.rankedFallbacks],
  };
}

async function decideTask(
  inputs: PairInputs,
  task: EvalTask,
  output: string,
): Promise<{ status: EvalTaskStatus; label?: string; abandonReason?: string }> {
  if (task.success.type === 'rubric') {
    if (inputs.verdict === undefined) return { status: 'missing' };
    return inputs.verdict.verdict === 'pass'
      ? { status: 'completed', label: 'completed' }
      : { status: 'failed', label: 'failed' };
  }
  const checked = await executeCheck(task, output, inputs.workspacesDir);
  if (!checked.ran) return { status: 'missing', abandonReason: checked.reason };
  return checked.passed
    ? { status: 'completed', label: checkLabel(task, true) }
    : { status: 'failed', label: checkLabel(task, false) };
}

async function runAttempt(
  client: HeimdallClient,
  inputs: PairInputs,
  request: RouteRequest,
  n: number,
): Promise<{ record: AttemptRecord; events: StreamEvent[] }> {
  const id = attemptId(inputs.taskSeq, inputs.configSeq, n);
  const scriptKey = `${inputs.task.id}::${inputs.candidate.name}::attempt${n}`;
  const script = inputs.scripts?.attempts[scriptKey];
  if (inputs.mode === 'replay' && script === undefined) {
    return {
      record: {
        attemptId: id,
        index: n,
        candidateId: inputs.candidate.candidate,
        latencyMs: 0,
        error: {
          code: 'INVALID_REQUEST',
          message: `no replay script for ${scriptKey}`,
          retryable: false,
        },
        retried: false,
      },
      events: [],
    };
  }
  if (inputs.mode === 'replay' && (script?.latencyMs ?? 0) > inputs.attemptDeadlineMs) {
    const revision: import('@heimdall/contracts').RevisionId | undefined =
      script?.route.candidateRevision;
    return {
      record: {
        attemptId: id,
        index: n,
        candidateId: inputs.candidate.candidate,
        ...(revision === undefined ? {} : { candidateRevision: revision }),
        latencyMs: inputs.attemptDeadlineMs,
        error: {
          code: 'DEADLINE_EXCEEDED',
          message: 'scripted latency exceeds attempt deadline',
          retryable: false,
        },
        retried: n > 1,
      },
      events: [],
    };
  }
  const started = inputs.now();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), inputs.attemptDeadlineMs);
  let events: StreamEvent[] = [];
  let thrown: HeimdallError | undefined;
  try {
    const invoked = await client.invoke(request, {
      stream: true,
      signal: controller.signal,
      timeoutMs: inputs.attemptDeadlineMs,
      idempotencyKey: id,
    });
    if (!isStream(invoked)) {
      thrown = {
        code: 'PROVIDER_PROTOCOL_ERROR',
        message: 'invoke returned JSON for a stream request',
        retryable: false,
      };
    } else {
      try {
        for await (const chunk of invoked) {
          events.push(chunk.event);
          if (chunk.event.kind === 'finish' || chunk.event.kind === 'error') break;
        }
      } catch (error) {
        thrown =
          error instanceof Error && error.name === 'AbortError'
            ? { code: 'DEADLINE_EXCEEDED', message: 'attempt deadline exceeded', retryable: false }
            : {
                code: 'STREAM_INTERRUPTED',
                message: error instanceof Error ? error.message : String(error),
                retryable: true,
              };
      }
    }
  } catch (error) {
    thrown = {
      code: 'PROVIDER_UNAVAILABLE',
      message: error instanceof Error ? error.message : String(error),
      retryable: true,
    };
  } finally {
    clearTimeout(timer);
  }
  const latencyMs = inputs.mode === 'replay' ? (script?.latencyMs ?? 0) : inputs.now() - started;
  const terminal = terminalOf(events);
  const usage = lastUsage(events);
  const priced = inputs.catalog.byCandidate.get(inputs.candidate.candidate);
  const spend = usage === undefined ? undefined : spendForUsage(usage, priced?.prices);
  const revision: import('@heimdall/contracts').RevisionId | undefined =
    script?.route.candidateRevision;
  return {
    record: {
      attemptId: id,
      index: n,
      candidateId: inputs.candidate.candidate,
      ...(revision === undefined ? {} : { candidateRevision: revision }),
      actualUnknownReason: 'not-reported-by-transport',
      ...(usage === undefined ? {} : { usage }),
      ...(spend?.spend === undefined ? {} : { spend: spend.spend }),
      ...(spend?.spend === undefined
        ? {
            spendUnknownReason:
              usage === undefined ? 'no-usage-reported' : (spend?.unknownReason ?? 'unknown'),
          }
        : {}),
      latencyMs,
      ...(terminal.finish === undefined ? {} : { finish: terminal.finish }),
      ...(terminal.error === undefined && thrown === undefined
        ? {}
        : { error: (terminal.error ?? thrown) as HeimdallError }),
      retried: n > 1,
    },
    events,
  };
}

function isStream(value: unknown): value is AsyncIterable<{ event: StreamEvent }> {
  return (
    typeof value === 'object' &&
    value !== null &&
    Symbol.asyncIterator in (value as Record<string, unknown>)
  );
}

async function loadCatalog(client: HeimdallClient): Promise<PriceIndex> {
  const listed = await client.listModels();
  const byCandidate = new Map<string, PriceEntry>();
  let catalogRevision: string | null = null;
  if (listed.ok) {
    catalogRevision = listed.value.revision;
    for (const record of listed.value.records) {
      byCandidate.set(record.candidateId, {
        prices: record.prices,
        alias: record.model.model,
        ...(record.model.resolvedRevision === undefined
          ? {}
          : { modelRevision: record.model.resolvedRevision }),
        revision: record.revision,
      });
    }
  }
  return { byCandidate, catalogRevision };
}

interface ReportInputs {
  readonly config: LoadedInputs['config'];
  readonly inputs: LoadedInputs;
  readonly splitDecision: ReturnType<typeof enforceSplits>;
  readonly catalog: PriceIndex;
  readonly results: TaskResult[];
  readonly totals: Record<string, bigint>;
  readonly unknownSpendAttempts: number;
  readonly generatedAt: string;
  readonly live: RunnerOptions['live'];
}

function buildReport(args: ReportInputs): EvalReport {
  const { config, inputs, splitDecision, catalog, results } = args;
  const aggregates = config.candidateConfigs.map((candidate) => {
    const rows = results.filter((result) => result.configName === candidate.name);
    const totals: Record<string, bigint> = {};
    let unknown = 0;
    const latencies: number[] = [];
    let completed = 0;
    let failed = 0;
    let abandoned = 0;
    let missing = 0;
    for (const row of rows) {
      if (row.status === 'completed') completed += 1;
      else if (row.status === 'failed') failed += 1;
      else if (row.status === 'abandoned') abandoned += 1;
      else missing += 1;
      for (const attempt of row.attempts) {
        if (attempt.spend === undefined) unknown += 1;
        else addSpend(totals, { spend: attempt.spend });
        latencies.push(attempt.latencyMs);
      }
    }
    latencies.sort((a, b) => a - b);
    return {
      configName: candidate.name,
      strategy: candidate.strategy,
      tasks: rows.length,
      completed,
      failed,
      abandoned,
      missing,
      knownSpend: renderTotals(totals),
      unknownSpendAttempts: unknown,
      costPerSuccessfulTask: divideTotals(totals, completed),
      medianLatencyMs:
        latencies.length === 0 ? null : (latencies[Math.floor(latencies.length / 2)] as number),
    };
  });
  const judges = [
    ...new Set(inputs.verdicts.map((verdict) => `${verdict.judge}@${verdict.judgeVersion}`)),
  ].sort();
  const runnableIds = new Set(splitDecision.runnable.map((task) => task.id));
  return {
    reportVersion: 'eval-report.v1',
    runId: config.runId,
    mode: config.mode,
    generatedAt: args.generatedAt,
    dataset: {
      tasksFile: config.tasksFile,
      tasksSha256: inputs.tasksSha256,
      splitsFile: config.splitsFile ?? null,
      splitsSealed: splitDecision.sealed,
      scriptsFile: config.scriptsFile ?? null,
      taskCount: inputs.tasks.length,
    },
    splits: {
      ran: ranSplits(inputs.tasks.filter((task) => runnableIds.has(task.id))),
      testSplitAuthorized: splitDecision.testAuthorized,
    },
    candidates: config.candidateConfigs.map((candidate) => {
      const entry = catalog.byCandidate.get(candidate.candidate);
      // Revision knowledge is attempt-level evidence: did any served attempt
      // actually report which revision ran? Catalog presence alone proves
      // nothing about what served.
      const servedRevision = results.some(
        (row) =>
          row.configName === candidate.name &&
          row.attempts.some((attempt) => attempt.candidateRevision !== undefined),
      );
      return {
        name: candidate.name,
        strategy: candidate.strategy,
        candidate: candidate.candidate,
        rationale: candidate.rationale,
        catalogRevision: catalog.catalogRevision,
        modelAlias: entry?.alias ?? null,
        revisionKnown: servedRevision,
      };
    }),
    budgets: {
      maxSpendTotal: config.budgets?.maxSpendTotal ?? null,
      maxSpendPerTask: config.budgets?.maxSpendPerTask ?? null,
      maxAttemptsPerTask: config.budgets?.maxAttemptsPerTask ?? 2,
      maxConcurrency: config.budgets?.maxConcurrency ?? 2,
    },
    credentials:
      args.live === undefined ? null : { required: ['HEIMDALL_BASE_URL', 'HEIMDALL_API_KEY'] },
    judge: inputs.verdicts.length === 0 ? null : { verdicts: inputs.verdicts.length, judges },
    results,
    aggregates,
    leakage: {
      testSplitRan: splitDecision.runnable.some((task) => task.split === 'test'),
      statement:
        splitDecision.testAuthorized === null
          ? 'The sealed test split did not run; only train/tune/example tasks ran.'
          : `The sealed test split ran under explicit authorization (${splitDecision.testAuthorized.reason} at ${splitDecision.testAuthorized.at}); train/tune tasks in this run are unaffected and the authorization is recorded here.`,
    },
  };
}
