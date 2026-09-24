// Run configuration loading and validation (T041). Every rejection names the
// file, the field, and the reason; nothing throws on user input except the
// filesystem itself. Task records are validated against the task-schema.v1
// shape by hand (small stable schema, no new dependency).
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type {
  EvalBudgets,
  EvalCandidateConfig,
  EvalCheckSpec,
  EvalRunConfig,
  EvalSplit,
  EvalTask,
  EvalTaskFamily,
  JudgeVerdict,
  ReplayScripts,
} from './types.js';

export interface LoadedInputs {
  readonly config: EvalRunConfig;
  readonly configDir: string;
  readonly tasks: EvalTask[];
  readonly tasksSha256: string;
  readonly scripts: ReplayScripts | null;
  readonly verdicts: JudgeVerdict[];
  readonly splits: SplitsFile | null;
}

export interface SplitsFile {
  readonly sealed: boolean;
  readonly partitions?: Record<string, { contents?: unknown }>;
}

export type ConfigError = {
  readonly file: string;
  readonly field: string;
  readonly reason: string;
};

function err(file: string, field: string, reason: string): ConfigError {
  return { file, field, reason };
}

/** Read one JSON file, reporting read/parse failures as config errors. Shared by config loaders. */
export function readJsonFile(
  file: string,
): { ok: true; value: unknown } | { ok: false; error: ConfigError } {
  let raw: string;
  try {
    raw = readFileSync(file, 'utf8');
  } catch (error) {
    return {
      ok: false,
      error: err(
        file,
        '$',
        `cannot read file: ${error instanceof Error ? error.message : String(error)}`,
      ),
    };
  }
  try {
    return { ok: true, value: JSON.parse(raw) as unknown };
  } catch (error) {
    return {
      ok: false,
      error: err(
        file,
        '$',
        `invalid JSON: ${error instanceof Error ? error.message : String(error)}`,
      ),
    };
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

const FAMILIES: EvalTaskFamily[] = [
  'bug-fix',
  'test-writing',
  'refactor',
  'documentation',
  'explanation',
  'tool-heavy',
  'ambiguous-follow-up',
  'chat',
  'rag',
  'modality-rejection',
];

const SPLITS: EvalSplit[] = ['train', 'tune', 'test', 'example'];

function checkSpec(
  value: unknown,
  file: string,
  field: string,
): { ok: true; value: EvalCheckSpec | undefined } | { ok: false; error: ConfigError } {
  if (value === undefined) return { ok: true, value: undefined };
  if (!isRecord(value)) return { ok: false, error: err(file, field, 'check must be an object') };
  if (typeof value['command'] !== 'string' || (value['command'] as string).length === 0) {
    return {
      ok: false,
      error: err(file, `${field}.command`, 'command must be a non-empty string (no shell strings)'),
    };
  }
  if (
    value['args'] !== undefined &&
    (!Array.isArray(value['args']) ||
      !(value['args'] as unknown[]).every((a) => typeof a === 'string'))
  ) {
    return { ok: false, error: err(file, `${field}.args`, 'args must be string[]') };
  }
  if (
    value['expectExit'] !== undefined &&
    (!Number.isInteger(value['expectExit']) || (value['expectExit'] as number) < 0)
  ) {
    return {
      ok: false,
      error: err(file, `${field}.expectExit`, 'expectExit must be a non-negative integer'),
    };
  }
  if (
    value['timeoutMs'] !== undefined &&
    (!Number.isInteger(value['timeoutMs']) || (value['timeoutMs'] as number) <= 0)
  ) {
    return {
      ok: false,
      error: err(file, `${field}.timeoutMs`, 'timeoutMs must be a positive integer'),
    };
  }
  if (value['kind'] !== undefined && value['kind'] !== 'tests' && value['kind'] !== 'completion') {
    return { ok: false, error: err(file, `${field}.kind`, "kind must be 'tests' or 'completion'") };
  }
  if (value['files'] !== undefined) {
    if (!isRecord(value['files']))
      return { ok: false, error: err(file, `${field}.files`, 'files must be an object') };
    for (const [name, content] of Object.entries(value['files'])) {
      if (name.length === 0 || name.includes('..') || name.startsWith('/')) {
        return {
          ok: false,
          error: err(file, `${field}.files`, `unsafe file name ${JSON.stringify(name)}`),
        };
      }
      if (typeof content !== 'string') {
        return {
          ok: false,
          error: err(
            file,
            `${field}.files`,
            `file ${JSON.stringify(name)} content must be a string`,
          ),
        };
      }
    }
  }
  return {
    ok: true,
    value: {
      command: value['command'] as string,
      ...(Array.isArray(value['args']) ? { args: [...(value['args'] as string[])] } : {}),
      ...(Number.isInteger(value['expectExit'])
        ? { expectExit: value['expectExit'] as number }
        : {}),
      ...(Number.isInteger(value['timeoutMs']) ? { timeoutMs: value['timeoutMs'] as number } : {}),
      ...(value['kind'] === 'tests' || value['kind'] === 'completion'
        ? { kind: value['kind'] }
        : {}),
      ...(isRecord(value['files'])
        ? { files: { ...(value['files'] as Record<string, string>) } }
        : {}),
    },
  };
}

function parseTask(
  value: unknown,
  file: string,
  index: number,
): { ok: true; value: EvalTask } | { ok: false; error: ConfigError } {
  const field = `tasks[${index}]`;
  if (!isRecord(value)) return { ok: false, error: err(file, field, 'task must be an object') };
  if (
    typeof value['id'] !== 'string' ||
    !/^[a-z0-9][a-z0-9_-]{1,127}$/.test(value['id'] as string)
  ) {
    return {
      ok: false,
      error: err(file, `${field}.id`, 'id must match ^[a-z0-9][a-z0-9_-]{1,127}$'),
    };
  }
  if (!FAMILIES.includes(value['family'] as EvalTaskFamily)) {
    return {
      ok: false,
      error: err(file, `${field}.family`, `family must be one of ${FAMILIES.join(', ')}`),
    };
  }
  const source = value['source'];
  if (
    !isRecord(source) ||
    typeof source['dataset'] !== 'string' ||
    source['dataset'].length === 0
  ) {
    return {
      ok: false,
      error: err(file, `${field}.source`, 'source.dataset must be a non-empty string'),
    };
  }
  if (typeof source['license'] !== 'string' || source['license'].length === 0) {
    return {
      ok: false,
      error: err(file, `${field}.source`, 'source.license must be a non-empty string'),
    };
  }
  if (
    typeof value['prompt'] !== 'string' ||
    (value['prompt'] as string).length === 0 ||
    (value['prompt'] as string).length > 20000
  ) {
    return { ok: false, error: err(file, `${field}.prompt`, 'prompt must be 1-20000 chars') };
  }
  const success = value['success'];
  if (!isRecord(success) || (success['type'] !== 'executable' && success['type'] !== 'rubric')) {
    return {
      ok: false,
      error: err(file, `${field}.success`, "success.type must be 'executable' or 'rubric'"),
    };
  }
  let check: EvalCheckSpec | undefined;
  if (success['type'] === 'executable') {
    const parsed = checkSpec(success['check'], file, `${field}.success.check`);
    if (!parsed.ok) return parsed;
    check = parsed.value;
  }
  if (!SPLITS.includes(value['split'] as EvalSplit)) {
    return {
      ok: false,
      error: err(file, `${field}.split`, `split must be one of ${SPLITS.join(', ')}`),
    };
  }
  const sandbox = value['sandbox'];
  if (
    !isRecord(sandbox) ||
    typeof sandbox['needs'] !== 'string' ||
    typeof sandbox['network'] !== 'boolean'
  ) {
    return {
      ok: false,
      error: err(file, `${field}.sandbox`, 'sandbox needs string + network boolean'),
    };
  }
  return {
    ok: true,
    value: {
      id: value['id'] as string,
      family: value['family'] as EvalTaskFamily,
      source: {
        dataset: source['dataset'] as string,
        ...(typeof source['repository'] === 'string'
          ? { repository: source['repository'] as string }
          : {}),
        ...(typeof source['commit'] === 'string' ? { commit: source['commit'] as string } : {}),
        ...(typeof source['instanceId'] === 'string'
          ? { instanceId: source['instanceId'] as string }
          : {}),
        license: source['license'] as string,
      },
      prompt: value['prompt'] as string,
      success:
        success['type'] === 'executable'
          ? { type: 'executable' as const, ...(check === undefined ? {} : { check }) }
          : {
              type: 'rubric' as const,
              ...(typeof success['rubricRef'] === 'string'
                ? { rubricRef: success['rubricRef'] as string }
                : {}),
            },
      split: value['split'] as EvalSplit,
      sandbox: { needs: sandbox['needs'] as string, network: sandbox['network'] as boolean },
    },
  };
}

function parseVerdict(
  value: unknown,
  file: string,
  index: number,
): { ok: true; value: JudgeVerdict } | { ok: false; error: ConfigError } {
  const field = `verdicts[${index}]`;
  if (!isRecord(value)) return { ok: false, error: err(file, field, 'verdict must be an object') };
  if (typeof value['taskId'] !== 'string' || (value['taskId'] as string).length === 0) {
    return { ok: false, error: err(file, `${field}.taskId`, 'taskId must be non-empty') };
  }
  if (value['verdict'] !== 'pass' && value['verdict'] !== 'fail') {
    return { ok: false, error: err(file, `${field}.verdict`, "verdict must be 'pass' or 'fail'") };
  }
  if (typeof value['judge'] !== 'string' || (value['judge'] as string).length === 0) {
    return { ok: false, error: err(file, `${field}.judge`, 'judge must be non-empty') };
  }
  if (typeof value['judgeVersion'] !== 'string' || (value['judgeVersion'] as string).length === 0) {
    return {
      ok: false,
      error: err(file, `${field}.judgeVersion`, 'judgeVersion must be non-empty'),
    };
  }
  return {
    ok: true,
    value: {
      taskId: value['taskId'] as string,
      verdict: value['verdict'],
      judge: value['judge'] as string,
      judgeVersion: value['judgeVersion'] as string,
      at: typeof value['at'] === 'string' ? (value['at'] as string) : '',
    },
  };
}

function parseBudgets(
  value: unknown,
  file: string,
): { ok: true; value: EvalBudgets | undefined } | { ok: false; error: ConfigError } {
  if (value === undefined) return { ok: true, value: undefined };
  if (!isRecord(value))
    return { ok: false, error: err(file, 'budgets', 'budgets must be an object') };
  for (const key of ['maxSpendTotal', 'maxSpendPerTask']) {
    if (
      value[key] !== undefined &&
      (typeof value[key] !== 'string' || !/^\d{1,18}(\.\d{1,9})?$/.test(value[key] as string))
    ) {
      return {
        ok: false,
        error: err(file, `budgets.${key}`, 'spend ceilings must be exact decimal strings'),
      };
    }
  }
  for (const key of [
    'maxAttemptsPerTask',
    'maxConcurrency',
    'runDeadlineMs',
    'attemptDeadlineMs',
  ]) {
    if (
      value[key] !== undefined &&
      (!Number.isInteger(value[key]) || (value[key] as number) <= 0)
    ) {
      return { ok: false, error: err(file, `budgets.${key}`, 'must be a positive integer') };
    }
  }
  return {
    ok: true,
    value: {
      ...(typeof value['maxSpendTotal'] === 'string'
        ? { maxSpendTotal: value['maxSpendTotal'] as string }
        : {}),
      ...(typeof value['maxSpendPerTask'] === 'string'
        ? { maxSpendPerTask: value['maxSpendPerTask'] as string }
        : {}),
      ...(Number.isInteger(value['maxAttemptsPerTask'])
        ? { maxAttemptsPerTask: value['maxAttemptsPerTask'] as number }
        : {}),
      ...(Number.isInteger(value['maxConcurrency'])
        ? { maxConcurrency: value['maxConcurrency'] as number }
        : {}),
      ...(Number.isInteger(value['runDeadlineMs'])
        ? { runDeadlineMs: value['runDeadlineMs'] as number }
        : {}),
      ...(Number.isInteger(value['attemptDeadlineMs'])
        ? { attemptDeadlineMs: value['attemptDeadlineMs'] as number }
        : {}),
    },
  };
}

function parseCandidate(
  value: unknown,
  file: string,
  index: number,
): { ok: true; value: EvalCandidateConfig } | { ok: false; error: ConfigError } {
  const field = `candidateConfigs[${index}]`;
  if (!isRecord(value))
    return { ok: false, error: err(file, field, 'candidate config must be an object') };
  if (typeof value['name'] !== 'string' || (value['name'] as string).length === 0) {
    return { ok: false, error: err(file, `${field}.name`, 'name must be non-empty') };
  }
  const strategies = ['strongest', 'cheapest-eligible', 'static-rule', 'baseline'];
  if (typeof value['strategy'] !== 'string' || !strategies.includes(value['strategy'] as string)) {
    return {
      ok: false,
      error: err(file, `${field}.strategy`, `strategy must be one of ${strategies.join(', ')}`),
    };
  }
  if (
    typeof value['candidate'] !== 'string' ||
    !/^cand_[A-Za-z0-9_-]{8,96}$/.test(value['candidate'] as string)
  ) {
    return { ok: false, error: err(file, `${field}.candidate`, 'candidate must be a cand_* id') };
  }
  if (typeof value['rationale'] !== 'string' || (value['rationale'] as string).length === 0) {
    return {
      ok: false,
      error: err(file, `${field}.rationale`, 'rationale must be non-empty (recorded verbatim)'),
    };
  }
  return {
    ok: true,
    value: {
      name: value['name'] as string,
      strategy: value['strategy'] as EvalCandidateConfig['strategy'],
      candidate: value['candidate'] as EvalCandidateConfig['candidate'],
      rationale: value['rationale'] as string,
    },
  };
}

/** Load and validate every run input. Paths in the config resolve against the config file's directory. */
export function loadInputs(
  configPath: string,
): { ok: true; value: LoadedInputs } | { ok: false; error: ConfigError } {
  const loaded = readJsonFile(configPath);
  if (!loaded.ok) return loaded;
  if (!isRecord(loaded.value))
    return { ok: false, error: err(configPath, '$', 'config must be an object') };
  const raw = loaded.value;
  const configDir = resolve(configPath, '..');
  const at = (relative: string): string => resolve(configDir, relative);

  if (typeof raw['runId'] !== 'string' || (raw['runId'] as string).length === 0) {
    return {
      ok: false,
      error: err(
        configPath,
        'runId',
        'runId must be non-empty (replay determinism needs a stable id)',
      ),
    };
  }
  if (raw['mode'] !== 'replay' && raw['mode'] !== 'live') {
    return { ok: false, error: err(configPath, 'mode', "mode must be 'replay' or 'live'") };
  }
  if (
    raw['mode'] === 'replay' &&
    (typeof raw['fixedNow'] !== 'string' || Number.isNaN(Date.parse(raw['fixedNow'] as string)))
  ) {
    return {
      ok: false,
      error: err(
        configPath,
        'fixedNow',
        'replay mode requires a fixed ISO timestamp for byte-identical reports',
      ),
    };
  }
  if (
    typeof raw['policyRef'] !== 'string' ||
    !/^pol_[A-Za-z0-9_-]{8,96}$/.test(raw['policyRef'] as string)
  ) {
    return { ok: false, error: err(configPath, 'policyRef', 'policyRef must be a pol_* id') };
  }
  if (typeof raw['tasksFile'] !== 'string' || (raw['tasksFile'] as string).length === 0) {
    return { ok: false, error: err(configPath, 'tasksFile', 'tasksFile must be non-empty') };
  }
  if (typeof raw['outDir'] !== 'string' || (raw['outDir'] as string).length === 0) {
    return { ok: false, error: err(configPath, 'outDir', 'outDir must be non-empty') };
  }
  if (
    !Array.isArray(raw['candidateConfigs']) ||
    (raw['candidateConfigs'] as unknown[]).length === 0
  ) {
    return {
      ok: false,
      error: err(configPath, 'candidateConfigs', 'at least one candidate config is required'),
    };
  }
  const candidateConfigs: EvalCandidateConfig[] = [];
  const names = new Set<string>();
  for (let i = 0; i < (raw['candidateConfigs'] as unknown[]).length; i += 1) {
    const parsed = parseCandidate((raw['candidateConfigs'] as unknown[])[i], configPath, i);
    if (!parsed.ok) return parsed;
    if (names.has(parsed.value.name)) {
      return {
        ok: false,
        error: err(
          configPath,
          `candidateConfigs[${i}].name`,
          `duplicate config name ${JSON.stringify(parsed.value.name)}`,
        ),
      };
    }
    names.add(parsed.value.name);
    candidateConfigs.push(parsed.value);
  }
  const budgets = parseBudgets(raw['budgets'], configPath);
  if (!budgets.ok) return budgets;

  const tasksPath = at(raw['tasksFile'] as string);
  const tasksRaw = readJsonFile(tasksPath);
  if (!tasksRaw.ok) return tasksRaw;
  if (!isRecord(tasksRaw.value) || !Array.isArray(tasksRaw.value['tasks'])) {
    return { ok: false, error: err(tasksPath, 'tasks', 'tasks file must be {tasks: [...]})') };
  }
  const tasks: EvalTask[] = [];
  const ids = new Set<string>();
  const list = tasksRaw.value['tasks'] as unknown[];
  for (let i = 0; i < list.length; i += 1) {
    const parsed = parseTask(list[i], tasksPath, i);
    if (!parsed.ok) return parsed;
    if (ids.has(parsed.value.id)) {
      return {
        ok: false,
        error: err(
          tasksPath,
          `tasks[${i}].id`,
          `duplicate task id ${JSON.stringify(parsed.value.id)}`,
        ),
      };
    }
    ids.add(parsed.value.id);
    tasks.push(parsed.value);
  }
  if (tasks.length === 0) {
    return { ok: false, error: err(tasksPath, 'tasks', 'at least one task is required') };
  }
  const tasksSha256 = createHash('sha256').update(readFileSync(tasksPath)).digest('hex');

  let scripts: ReplayScripts | null = null;
  if (raw['scriptsFile'] !== undefined) {
    if (typeof raw['scriptsFile'] !== 'string' || (raw['scriptsFile'] as string).length === 0) {
      return { ok: false, error: err(configPath, 'scriptsFile', 'scriptsFile must be non-empty') };
    }
    const scriptsPath = at(raw['scriptsFile'] as string);
    const scriptsRaw = readJsonFile(scriptsPath);
    if (!scriptsRaw.ok) return scriptsRaw;
    if (
      !isRecord(scriptsRaw.value) ||
      !Array.isArray(scriptsRaw.value['catalog']) ||
      !isRecord(scriptsRaw.value['attempts'])
    ) {
      return {
        ok: false,
        error: err(scriptsPath, '$', 'scripts file must be {catalog: [...], attempts: {...}}'),
      };
    }
    scripts = scriptsRaw.value as unknown as ReplayScripts;
  }

  const verdicts: JudgeVerdict[] = [];
  if (raw['judgeVerdictsFile'] !== undefined) {
    if (
      typeof raw['judgeVerdictsFile'] !== 'string' ||
      (raw['judgeVerdictsFile'] as string).length === 0
    ) {
      return {
        ok: false,
        error: err(configPath, 'judgeVerdictsFile', 'judgeVerdictsFile must be non-empty'),
      };
    }
    const verdictsPath = at(raw['judgeVerdictsFile'] as string);
    const verdictsRaw = readJsonFile(verdictsPath);
    if (!verdictsRaw.ok) return verdictsRaw;
    if (!isRecord(verdictsRaw.value) || !Array.isArray(verdictsRaw.value['verdicts'])) {
      return {
        ok: false,
        error: err(verdictsPath, 'verdicts', 'verdicts file must be {verdicts: [...]})'),
      };
    }
    const seen = new Set<string>();
    const vlist = verdictsRaw.value['verdicts'] as unknown[];
    for (let i = 0; i < vlist.length; i += 1) {
      const parsed = parseVerdict(vlist[i], verdictsPath, i);
      if (!parsed.ok) return parsed;
      if (!ids.has(parsed.value.taskId)) {
        return {
          ok: false,
          error: err(
            verdictsPath,
            `verdicts[${i}].taskId`,
            `unknown task ${JSON.stringify(parsed.value.taskId)}`,
          ),
        };
      }
      if (seen.has(parsed.value.taskId)) {
        return {
          ok: false,
          error: err(
            verdictsPath,
            `verdicts[${i}].taskId`,
            `duplicate verdict for ${JSON.stringify(parsed.value.taskId)}`,
          ),
        };
      }
      seen.add(parsed.value.taskId);
      verdicts.push(parsed.value);
    }
  }

  let splits: SplitsFile | null = null;
  const splitsFile = typeof raw['splitsFile'] === 'string' ? at(raw['splitsFile'] as string) : null;
  if (splitsFile !== null) {
    const splitsRaw = readJsonFile(splitsFile);
    if (!splitsRaw.ok) return splitsRaw;
    if (!isRecord(splitsRaw.value) || typeof splitsRaw.value['sealed'] !== 'boolean') {
      return {
        ok: false,
        error: err(splitsFile, 'sealed', 'splits file must carry a sealed boolean'),
      };
    }
    splits = { sealed: splitsRaw.value['sealed'] as boolean };
  }

  const config: EvalRunConfig = {
    runId: raw['runId'] as string,
    mode: raw['mode'] as 'replay' | 'live',
    policyRef: raw['policyRef'] as string,
    tasksFile: tasksPath,
    ...(typeof raw['scriptsFile'] === 'string'
      ? { scriptsFile: at(raw['scriptsFile'] as string) }
      : {}),
    ...(typeof raw['judgeVerdictsFile'] === 'string'
      ? { judgeVerdictsFile: at(raw['judgeVerdictsFile'] as string) }
      : {}),
    ...(splitsFile === null ? {} : { splitsFile }),
    outDir: at(raw['outDir'] as string),
    candidateConfigs,
    ...(budgets.value === undefined ? {} : { budgets: budgets.value }),
    ...(typeof raw['fixedNow'] === 'string' ? { fixedNow: raw['fixedNow'] as string } : {}),
  };
  return { ok: true, value: { config, configDir, tasks, tasksSha256, scripts, verdicts, splits } };
}
