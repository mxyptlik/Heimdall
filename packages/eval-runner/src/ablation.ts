// Tool-selection ablation analysis (T043). Consumes two committed inputs:
// the ablation dataset (tasks, catalogs, essentials, relevance, fixture or
// recorded outcomes, targets) and the selection observations produced by the
// real selection code in the gateway harness. Computes essential-tool recall,
// schema-token spend, recovery/repair counts, fixture/live outcomes, and the
// gate verdicts that decide which shortlist settings may be recommended.
//
// Honesty rules enforced here:
// - Essential recall is a hard gate: a configuration that loses an essential
//   tool is rejected regardless of how many tokens it saves.
// - Outcome observations gate second: a configuration whose recorded runs
//   failed tasks is rejected even when it is the cheapest.
// - Nothing is recommended below the token-savings bar; the full-catalog
//   baseline is the honest default when no subset saves enough.
// - Feature decisions are recorded with reasons; complexity/goal/hedging
//   features are rejected by validation, never compared.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { compareDecimals, type Money, type ToolDefinition } from '@heimdall/contracts';
import { addSpend, divideTotals, renderTotals } from './money.js';
import { canonicalJson } from './report.js';
import type { ConfigError } from './config.js';

export type AblationMode = 'passthrough' | 'select' | 'compose';
export type RelevanceSource = 'none' | 'judgments';
export type ObservationKind = 'fixture' | 'recorded-live';

export interface AblationTargets {
  /** Minimum per-config essential-tool recall (decimal 0..1). */
  readonly minEssentialRecall: string;
  /** Minimum schema-token savings versus the baseline for a recommendation. */
  readonly minTokenSavingsRatio: string;
  /** Minimum completion rate over tasks with outcome observations (decimal 0..1). */
  readonly minCompletionRate: string;
  /** Minimum tasks the dataset must carry. */
  readonly minTasks: number;
  /** Upper bound the gateway harness measures pure selection overhead against (ms). */
  readonly selectionOverheadBudgetMs: number;
}

export interface AblationConfig {
  readonly name: string;
  readonly mode: AblationMode;
  readonly relevanceSource: RelevanceSource;
  readonly settings: {
    readonly relevanceThreshold?: number;
    readonly tokenBudget?: number;
    readonly countCap?: number;
  };
  readonly description: string;
}

export interface AblationCandidateFixture {
  readonly candidateId: string;
  readonly safeInputTokens: number;
  readonly safeOutputTokens: number;
  readonly outputReserveTokens: number;
}

export interface AblationOutcome {
  readonly completed: boolean;
  readonly recoveryRequests: number;
  readonly spend: Money;
}

export interface AblationTask {
  readonly id: string;
  readonly prompt: string;
  readonly catalog: readonly ToolDefinition[];
  readonly essentialToolIds: readonly string[];
  readonly candidates?: readonly AblationCandidateFixture[];
  readonly plannerEstimateTokens?: number;
  readonly relevance: Readonly<Record<string, number>>;
  readonly outcomes: Readonly<Record<string, AblationOutcome>>;
}

export interface AblationDataset {
  readonly datasetVersion: string;
  readonly observationKind: ObservationKind;
  readonly provenance: string;
  readonly configs: readonly AblationConfig[];
  readonly targets: AblationTargets;
  readonly tasks: readonly AblationTask[];
}

export interface SelectionObservation {
  readonly visibleToolIds: readonly string[];
  readonly schemaTokens: number;
  readonly passesUsed: number | null;
  readonly error: { readonly code: string; readonly message: string } | null;
  readonly omitted: readonly { readonly id: string; readonly reason: string }[];
}

export interface AblationObservations {
  readonly observationVersion: string;
  readonly datasetSha256: string;
  readonly generatedBy: string;
  readonly tasks: Readonly<Record<string, Readonly<Record<string, SelectionObservation>>>>;
}

export interface AblationConfigFile {
  readonly ablationId: string;
  readonly datasetFile: string;
  readonly observationsFile: string;
  readonly outDir: string;
  readonly fixedNow?: string;
}

/** Features that must never appear in tool-selection ablations (product exclusions). */
export const FORBIDDEN_ABLATION_TERMS = ['complexity', 'goal', 'hedging', 'planning'] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function err(file: string, field: string, reason: string): ConfigError {
  return { file, field, reason };
}

function decimal(value: unknown): boolean {
  return typeof value === 'string' && /^(0(\.\d{1,9})?|1(\.0{1,9})?)$/.test(value);
}

function checkForbiddenTerms(file: string, where: string, text: string): ConfigError[] {
  const errors: ConfigError[] = [];
  const lower = text.toLowerCase();
  for (const term of FORBIDDEN_ABLATION_TERMS) {
    if (lower.includes(term)) {
      errors.push(
        err(file, where, `ablation must not carry excluded feature term ${JSON.stringify(term)}`),
      );
    }
  }
  return errors;
}

function rate(numerator: number, denominator: number): string {
  if (denominator <= 0) return '1.0000';
  return (numerator / denominator).toFixed(4);
}

/** Validate the ablation dataset. */
export function validateAblationDataset(
  value: unknown,
  file: string,
): { ok: true; value: AblationDataset } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, '$', 'dataset must be an object')] };
  for (const field of ['datasetVersion', 'provenance']) {
    if (typeof value[field] !== 'string' || (value[field] as string).length === 0) {
      errors.push(err(file, field, 'must be a non-empty string'));
    }
  }
  if (value['observationKind'] !== 'fixture' && value['observationKind'] !== 'recorded-live') {
    errors.push(err(file, 'observationKind', "must be 'fixture' or 'recorded-live'"));
  }
  const targets = value['targets'];
  if (!isRecord(targets)) {
    errors.push(err(file, 'targets', 'targets must be an object'));
  } else {
    for (const field of ['minEssentialRecall', 'minTokenSavingsRatio', 'minCompletionRate']) {
      if (!decimal(targets[field]))
        errors.push(err(file, `targets.${field}`, 'must be a decimal string in [0,1]'));
    }
    if (!Number.isInteger(targets['minTasks']) || (targets['minTasks'] as number) < 1) {
      errors.push(err(file, 'targets.minTasks', 'must be a positive integer'));
    }
    if (
      !Number.isInteger(targets['selectionOverheadBudgetMs']) ||
      (targets['selectionOverheadBudgetMs'] as number) < 1
    ) {
      errors.push(err(file, 'targets.selectionOverheadBudgetMs', 'must be a positive integer'));
    }
  }
  const configs = value['configs'];
  if (!Array.isArray(configs) || configs.length < 2) {
    errors.push(err(file, 'configs', 'at least two configs are required'));
  } else {
    const names = new Set<string>();
    let passthrough = 0;
    configs.forEach((config: unknown, index: number) => {
      const field = `configs[${index}]`;
      if (!isRecord(config)) {
        errors.push(err(file, field, 'config must be an object'));
        return;
      }
      const name = config['name'];
      if (typeof name !== 'string' || name.length === 0) {
        errors.push(err(file, `${field}.name`, 'must be non-empty'));
      } else if (names.has(name)) {
        errors.push(err(file, `${field}.name`, `duplicate config name ${JSON.stringify(name)}`));
      } else {
        names.add(name);
      }
      if (
        config['mode'] !== 'passthrough' &&
        config['mode'] !== 'select' &&
        config['mode'] !== 'compose'
      ) {
        errors.push(err(file, `${field}.mode`, "must be 'passthrough', 'select', or 'compose'"));
      }
      if (config['mode'] === 'passthrough') passthrough += 1;
      if (config['relevanceSource'] !== 'none' && config['relevanceSource'] !== 'judgments') {
        errors.push(err(file, `${field}.relevanceSource`, "must be 'none' or 'judgments'"));
      }
      if (
        typeof config['description'] !== 'string' ||
        (config['description'] as string).length === 0
      ) {
        errors.push(err(file, `${field}.description`, 'must be non-empty'));
      } else {
        errors.push(
          ...checkForbiddenTerms(file, `${field}.description`, config['description'] as string),
        );
      }
      if (typeof name === 'string') {
        errors.push(...checkForbiddenTerms(file, `${field}.name`, name));
      }
      const settings = config['settings'];
      if (!isRecord(settings)) {
        errors.push(err(file, `${field}.settings`, 'must be an object'));
      } else {
        for (const key of ['relevanceThreshold', 'tokenBudget', 'countCap']) {
          const setting = settings[key];
          if (setting !== undefined && (typeof setting !== 'number' || !Number.isFinite(setting))) {
            errors.push(
              err(file, `${field}.settings.${key}`, 'must be a finite number when present'),
            );
          }
        }
      }
    });
    if (passthrough !== 1) {
      errors.push(
        err(file, 'configs', `exactly one passthrough baseline is required, found ${passthrough}`),
      );
    }
  }
  const tasks = value['tasks'];
  if (!Array.isArray(tasks) || tasks.length === 0) {
    errors.push(err(file, 'tasks', 'must be a non-empty array'));
    return { ok: false, errors };
  }
  if (
    isRecord(targets) &&
    Number.isInteger(targets['minTasks']) &&
    tasks.length < (targets['minTasks'] as number)
  ) {
    errors.push(
      err(
        file,
        'tasks',
        `dataset carries ${tasks.length} tasks, below minTasks ${targets['minTasks']}`,
      ),
    );
  }
  const taskIds = new Set<string>();
  const configNames = new Set(
    Array.isArray(configs)
      ? configs.flatMap((config: unknown) =>
          isRecord(config) && typeof config['name'] === 'string' ? [config['name'] as string] : [],
        )
      : [],
  );
  tasks.forEach((task: unknown, index: number) => {
    const field = `tasks[${index}]`;
    if (!isRecord(task)) {
      errors.push(err(file, field, 'task must be an object'));
      return;
    }
    const id = task['id'];
    if (typeof id !== 'string' || id.length === 0) {
      errors.push(err(file, `${field}.id`, 'must be non-empty'));
    } else if (taskIds.has(id)) {
      errors.push(err(file, `${field}.id`, `duplicate task id ${JSON.stringify(id)}`));
    } else {
      taskIds.add(id);
    }
    const catalog = task['catalog'];
    if (!Array.isArray(catalog) || catalog.length === 0) {
      errors.push(err(file, `${field}.catalog`, 'must be a non-empty array'));
      return;
    }
    const catalogIds = new Set<string>();
    const essentialDefinitions = new Set<string>();
    catalog.forEach((definition: unknown, definitionIndex: number) => {
      if (!isRecord(definition) || typeof definition['id'] !== 'string') {
        errors.push(
          err(file, `${field}.catalog[${definitionIndex}]`, 'definition must carry a string id'),
        );
        return;
      }
      catalogIds.add(definition['id'] as string);
      if (definition['essential'] === true) essentialDefinitions.add(definition['id'] as string);
    });
    const essentialToolIds = task['essentialToolIds'];
    if (!Array.isArray(essentialToolIds) || essentialToolIds.length === 0) {
      errors.push(err(file, `${field}.essentialToolIds`, 'must be a non-empty array'));
    } else {
      const listed = new Set(essentialToolIds as string[]);
      for (const toolId of listed) {
        if (!catalogIds.has(toolId)) {
          errors.push(
            err(file, `${field}.essentialToolIds`, `essential ${toolId} is not in the catalog`),
          );
        }
      }
      for (const definition of essentialDefinitions) {
        if (!listed.has(definition)) {
          errors.push(
            err(
              file,
              `${field}.essentialToolIds`,
              `essential definition ${definition} is not listed`,
            ),
          );
        }
      }
    }
    const relevance = task['relevance'];
    if (!isRecord(relevance)) {
      errors.push(err(file, `${field}.relevance`, 'must be an object'));
    } else {
      for (const [toolId, score] of Object.entries(relevance)) {
        if (!catalogIds.has(toolId)) {
          errors.push(
            err(file, `${field}.relevance`, `relevance names ${toolId}, not in the catalog`),
          );
        }
        if (typeof score !== 'number' || !Number.isFinite(score) || score < 0 || score > 1) {
          errors.push(err(file, `${field}.relevance.${toolId}`, 'must be in [0,1]'));
        }
      }
    }
    const outcomes = task['outcomes'];
    if (!isRecord(outcomes)) {
      errors.push(err(file, `${field}.outcomes`, 'must be an object'));
    } else {
      for (const [configName, outcome] of Object.entries(outcomes)) {
        if (!configNames.has(configName)) {
          errors.push(err(file, `${field}.outcomes.${configName}`, 'names an unknown config'));
        }
        if (!isRecord(outcome) || typeof outcome['completed'] !== 'boolean') {
          errors.push(
            err(file, `${field}.outcomes.${configName}`, 'must carry a completed boolean'),
          );
          continue;
        }
        if (
          !Number.isInteger(outcome['recoveryRequests']) ||
          (outcome['recoveryRequests'] as number) < 0
        ) {
          errors.push(
            err(
              file,
              `${field}.outcomes.${configName}`,
              'recoveryRequests must be a non-negative integer',
            ),
          );
        }
        const spend = outcome['spend'];
        if (
          !isRecord(spend) ||
          typeof spend['currency'] !== 'string' ||
          typeof spend['amount'] !== 'string'
        ) {
          errors.push(
            err(file, `${field}.outcomes.${configName}`, 'spend must carry currency and amount'),
          );
        }
      }
    }
    const candidates = task['candidates'];
    if (candidates !== undefined) {
      if (!Array.isArray(candidates) || candidates.length === 0) {
        errors.push(err(file, `${field}.candidates`, 'must be a non-empty array when present'));
      } else {
        candidates.forEach((candidate: unknown, candidateIndex: number) => {
          if (
            !isRecord(candidate) ||
            typeof candidate['candidateId'] !== 'string' ||
            !Number.isInteger(candidate['safeInputTokens']) ||
            !Number.isInteger(candidate['safeOutputTokens']) ||
            !Number.isInteger(candidate['outputReserveTokens'])
          ) {
            errors.push(
              err(
                file,
                `${field}.candidates[${candidateIndex}]`,
                'must carry candidateId and integer capacity fields',
              ),
            );
          }
        });
      }
    }
    if (
      task['plannerEstimateTokens'] !== undefined &&
      (!Number.isInteger(task['plannerEstimateTokens']) ||
        (task['plannerEstimateTokens'] as number) < 0)
    ) {
      errors.push(
        err(file, `${field}.plannerEstimateTokens`, 'must be a non-negative integer when present'),
      );
    }
  });
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: value as unknown as AblationDataset };
}

/** Validate selection observations against their dataset. */
export function validateAblationObservations(
  value: unknown,
  dataset: AblationDataset,
  datasetSha256: string,
  file: string,
): { ok: true; value: AblationObservations } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value))
    return { ok: false, errors: [err(file, '$', 'observations must be an object')] };
  if (value['observationVersion'] !== 'tool-selection-observations.v1') {
    errors.push(err(file, 'observationVersion', 'must be tool-selection-observations.v1'));
  }
  if (value['datasetSha256'] !== datasetSha256) {
    errors.push(
      err(
        file,
        'datasetSha256',
        `observations were generated from a different dataset (${String(value['datasetSha256'])})`,
      ),
    );
  }
  const tasks = value['tasks'];
  if (!isRecord(tasks)) {
    errors.push(err(file, 'tasks', 'must be an object'));
    return { ok: false, errors };
  }
  for (const task of dataset.tasks) {
    const perConfig = tasks[task.id];
    if (!isRecord(perConfig)) {
      errors.push(err(file, `tasks.${task.id}`, 'missing observations for this task'));
      continue;
    }
    const catalogIds = new Set(task.catalog.map((definition) => definition.id));
    for (const config of dataset.configs) {
      const observation = perConfig[config.name];
      if (!isRecord(observation)) {
        errors.push(err(file, `tasks.${task.id}.${config.name}`, 'missing observation'));
        continue;
      }
      const visible = observation['visibleToolIds'];
      if (!Array.isArray(visible) || !visible.every((id) => typeof id === 'string')) {
        errors.push(
          err(file, `tasks.${task.id}.${config.name}.visibleToolIds`, 'must be a string array'),
        );
        continue;
      }
      for (const toolId of visible as string[]) {
        if (!catalogIds.has(toolId)) {
          errors.push(
            err(
              file,
              `tasks.${task.id}.${config.name}.visibleToolIds`,
              `${toolId} is not in the task catalog`,
            ),
          );
        }
      }
      if (
        !Number.isInteger(observation['schemaTokens']) ||
        (observation['schemaTokens'] as number) < 0
      ) {
        errors.push(
          err(
            file,
            `tasks.${task.id}.${config.name}.schemaTokens`,
            'must be a non-negative integer',
          ),
        );
      }
    }
  }
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: value as unknown as AblationObservations };
}

/** Validate the ablation config file. */
export function validateAblationConfig(
  value: unknown,
  file: string,
): { ok: true; value: AblationConfigFile } | { ok: false; errors: ConfigError[] } {
  const errors: ConfigError[] = [];
  if (!isRecord(value)) return { ok: false, errors: [err(file, '$', 'config must be an object')] };
  for (const field of ['ablationId', 'datasetFile', 'observationsFile', 'outDir']) {
    if (typeof value[field] !== 'string' || (value[field] as string).length === 0) {
      errors.push(err(file, field, 'must be a non-empty string'));
    }
  }
  if (value['fixedNow'] !== undefined && Number.isNaN(Date.parse(value['fixedNow'] as string))) {
    errors.push(err(file, 'fixedNow', 'must be an ISO timestamp when present'));
  }
  if (errors.length > 0) return { ok: false, errors };
  return {
    ok: true,
    value: {
      ablationId: value['ablationId'] as string,
      datasetFile: value['datasetFile'] as string,
      observationsFile: value['observationsFile'] as string,
      outDir: value['outDir'] as string,
      ...(typeof value['fixedNow'] === 'string' ? { fixedNow: value['fixedNow'] as string } : {}),
    },
  };
}

export interface AblationTaskRow {
  readonly taskId: string;
  readonly essentialCount: number;
  readonly visibleCount: number;
  readonly visibleEssentials: number;
  readonly essentialRecall: string;
  readonly schemaTokens: number;
  readonly passesUsed: number | null;
  readonly errorCode: string | null;
  readonly omitted: readonly { readonly id: string; readonly reason: string }[];
  readonly completed: boolean | null;
  readonly recoveryRequests: number | null;
  readonly spend: Money | null;
}

export interface AblationAggregate {
  readonly configName: string;
  readonly mode: AblationMode;
  readonly description: string;
  readonly tasks: number;
  readonly minEssentialRecall: string;
  readonly meanEssentialRecall: string;
  readonly totalSchemaTokens: number;
  readonly savingsRatioVsBaseline: string;
  readonly repairPasses: number;
  readonly errorTasks: readonly string[];
  readonly completedTasks: number;
  readonly outcomeTasks: number;
  readonly completionRate: string | null;
  readonly totalRecoveryRequests: number;
  readonly spend: Readonly<Record<string, string>>;
  /** Spend divided by completed tasks, per currency; empty when nothing completed. */
  readonly successfulTaskCost: Readonly<Record<string, string>>;
  readonly unknownSpendTasks: number;
  readonly rows: readonly AblationTaskRow[];
}

export interface AblationVerdict {
  readonly configName: string;
  readonly verdict: 'recommended' | 'qualified' | 'rejected';
  readonly reasons: readonly string[];
}

export interface AblationFeatureDecision {
  readonly feature: string;
  readonly decision: 'keep' | 'keep-as-fallback' | 'remove-from-consideration';
  readonly reasons: readonly string[];
}

export interface AblationReport {
  readonly reportVersion: 'tool-selection-ablation.v1';
  readonly ablationId: string;
  readonly generatedAt: string;
  readonly observationKind: ObservationKind;
  readonly status: 'fixture-provisional' | 'live-measured';
  readonly dataset: {
    readonly datasetVersion: string;
    readonly sha256: string;
    readonly provenance: string;
    readonly baselineConfig: string;
    readonly configs: readonly AblationConfig[];
  };
  readonly targets: AblationTargets;
  readonly aggregates: readonly AblationAggregate[];
  readonly verdicts: readonly AblationVerdict[];
  readonly featureDecisions: readonly AblationFeatureDecision[];
  readonly settings: {
    readonly recommendedConfig: string | null;
    readonly relevanceThreshold: number | null;
    readonly tokenBudget: number | null;
    readonly countCap: number | null;
    readonly rationale: string;
    readonly provisional: boolean;
    readonly sampleTasks: number;
  };
  readonly latency: {
    readonly selectionOverheadBudgetMs: number;
    readonly measuredIn: string;
    readonly statement: string;
  };
  readonly notes: string;
}

function atLeast(value: string, target: string): boolean {
  const compared = compareDecimals(value, target);
  if (compared === undefined)
    throw new Error(`malformed decimal in ablation comparison: ${value} vs ${target}`);
  return compared >= 0;
}

/** Run the ablation analysis over validated inputs. Pure and deterministic. */
export function analyzeAblation(args: {
  readonly ablationId: string;
  readonly dataset: AblationDataset;
  readonly observations: AblationObservations;
  readonly datasetSha256: string;
  readonly generatedAt: string;
}): AblationReport {
  const { ablationId, dataset, observations, datasetSha256, generatedAt } = args;
  const baseline = dataset.configs.find((config) => config.mode === 'passthrough');
  if (baseline === undefined) throw new Error('ablation dataset has no passthrough baseline');

  const aggregates: AblationAggregate[] = dataset.configs.map((config) => {
    const rows: AblationTaskRow[] = [];
    const spendTotals: Record<string, bigint> = {};
    let unknownSpend = 0;
    let recallSum = 0;
    let minRecall = '1.0000';
    let totalTokens = 0;
    let repairPasses = 0;
    let completed = 0;
    let outcomeTasks = 0;
    let recovery = 0;
    const errorTasks: string[] = [];
    for (const task of dataset.tasks) {
      const observation = observations.tasks[task.id]?.[config.name];
      if (observation === undefined)
        throw new Error(`missing observation ${task.id}/${config.name}`);
      const essentials = task.essentialToolIds;
      const visibleEssentials = essentials.filter((id) =>
        observation.visibleToolIds.includes(id),
      ).length;
      const recall = rate(visibleEssentials, essentials.length);
      recallSum += essentials.length === 0 ? 1 : visibleEssentials / essentials.length;
      if (!atLeast(recall, minRecall)) minRecall = recall;
      totalTokens += observation.schemaTokens;
      if (observation.passesUsed !== null && observation.passesUsed > 1) repairPasses += 1;
      if (observation.error !== null) errorTasks.push(task.id);
      const outcome = task.outcomes[config.name];
      if (outcome !== undefined) {
        outcomeTasks += 1;
        if (outcome.completed) completed += 1;
        recovery += outcome.recoveryRequests;
        const added = addSpend(spendTotals, { spend: outcome.spend });
        if (added.unknown) unknownSpend += 1;
      }
      rows.push({
        taskId: task.id,
        essentialCount: essentials.length,
        visibleCount: observation.visibleToolIds.length,
        visibleEssentials,
        essentialRecall: recall,
        schemaTokens: observation.schemaTokens,
        passesUsed: observation.passesUsed,
        errorCode: observation.error?.code ?? null,
        omitted: [...observation.omitted],
        completed: outcome?.completed ?? null,
        recoveryRequests: outcome?.recoveryRequests ?? null,
        spend: outcome?.spend ?? null,
      });
    }
    return {
      configName: config.name,
      mode: config.mode,
      description: config.description,
      tasks: dataset.tasks.length,
      minEssentialRecall: minRecall,
      meanEssentialRecall: rate(recallSum, dataset.tasks.length),
      totalSchemaTokens: totalTokens,
      savingsRatioVsBaseline: '0.0000',
      repairPasses,
      errorTasks,
      completedTasks: completed,
      outcomeTasks,
      completionRate: outcomeTasks === 0 ? null : rate(completed, outcomeTasks),
      totalRecoveryRequests: recovery,
      spend: renderTotals(spendTotals),
      successfulTaskCost: divideTotals(spendTotals, completed),
      unknownSpendTasks: unknownSpend,
      rows,
    };
  });

  const baselineAggregate = aggregates.find((aggregate) => aggregate.configName === baseline.name);
  if (baselineAggregate === undefined) throw new Error('baseline aggregate missing');
  const withSavings = aggregates.map((aggregate) => ({
    ...aggregate,
    savingsRatioVsBaseline:
      baselineAggregate.totalSchemaTokens === 0
        ? '0.0000'
        : rate(
            baselineAggregate.totalSchemaTokens - aggregate.totalSchemaTokens,
            baselineAggregate.totalSchemaTokens,
          ),
  }));

  const verdicts: AblationVerdict[] = withSavings.map((aggregate) => {
    const reasons: string[] = [];
    let rejected = false;
    if (!atLeast(aggregate.minEssentialRecall, dataset.targets.minEssentialRecall)) {
      rejected = true;
      const failing = aggregate.rows
        .filter((row) => !atLeast(row.essentialRecall, dataset.targets.minEssentialRecall))
        .map((row) => `${row.taskId} (${row.visibleEssentials}/${row.essentialCount})`);
      reasons.push(
        `essential recall ${aggregate.minEssentialRecall} is below ${dataset.targets.minEssentialRecall}: ${failing.join(', ')}`,
      );
    }
    if (aggregate.errorTasks.length > 0) {
      rejected = true;
      reasons.push(`selection failed on tasks: ${aggregate.errorTasks.join(', ')}`);
    }
    if (
      aggregate.completionRate !== null &&
      !atLeast(aggregate.completionRate, dataset.targets.minCompletionRate)
    ) {
      rejected = true;
      const failed = aggregate.rows
        .filter((row) => row.completed === false)
        .map((row) => row.taskId);
      reasons.push(
        `completion rate ${aggregate.completionRate} is below ${dataset.targets.minCompletionRate}: failed ${failed.join(', ')}`,
      );
    }
    if (rejected) return { configName: aggregate.configName, verdict: 'rejected', reasons };
    if (aggregate.configName === baseline.name) {
      return {
        configName: aggregate.configName,
        verdict: 'qualified',
        reasons: ['baseline: full catalog keeps every tool but saves nothing'],
      };
    }
    if (!atLeast(aggregate.savingsRatioVsBaseline, dataset.targets.minTokenSavingsRatio)) {
      return {
        configName: aggregate.configName,
        verdict: 'qualified',
        reasons: [
          `savings ${aggregate.savingsRatioVsBaseline} is below the ${dataset.targets.minTokenSavingsRatio} bar`,
        ],
      };
    }
    return {
      configName: aggregate.configName,
      verdict: 'qualified',
      reasons: ['meets recall, outcome, and savings gates'],
    };
  });

  const qualified = withSavings.filter(
    (aggregate) =>
      verdicts.find((verdict) => verdict.configName === aggregate.configName)?.verdict ===
      'qualified',
  );
  /** Single-currency spend per completed task, when outcomes allow it. */
  const successfulCost = (aggregate: AblationAggregate): string | null => {
    const entries = Object.entries(aggregate.successfulTaskCost);
    return entries.length === 1 ? (entries[0]?.[1] ?? null) : null;
  };
  const ranked = [...qualified].sort((a, b) => {
    // Product goal first: cost of successful work. Fall back to schema tokens
    // when outcomes are missing or span multiple currencies.
    const costA = successfulCost(a);
    const costB = successfulCost(b);
    if (costA !== null && costB !== null) {
      const compared = compareDecimals(costA, costB);
      if (compared !== undefined && compared !== 0) return compared;
    }
    if (a.totalSchemaTokens !== b.totalSchemaTokens)
      return a.totalSchemaTokens - b.totalSchemaTokens;
    if (a.totalRecoveryRequests !== b.totalRecoveryRequests) {
      return a.totalRecoveryRequests - b.totalRecoveryRequests;
    }
    if (a.repairPasses !== b.repairPasses) return a.repairPasses - b.repairPasses;
    return a.configName < b.configName ? -1 : 1;
  });
  const candidateWinner = ranked.find((aggregate) => aggregate.configName !== baseline.name);
  let recommended: AblationAggregate | undefined;
  let recommendationReason = '';
  if (candidateWinner === undefined) {
    recommended = baselineAggregate;
    recommendationReason =
      'no non-baseline config qualifies; the full-catalog baseline is preferred';
  } else if (
    !atLeast(candidateWinner.savingsRatioVsBaseline, dataset.targets.minTokenSavingsRatio)
  ) {
    recommended = baselineAggregate;
    recommendationReason = `best qualifier ${candidateWinner.configName} saves ${candidateWinner.savingsRatioVsBaseline}, below the ${dataset.targets.minTokenSavingsRatio} bar; baseline preferred`;
  } else {
    recommended = candidateWinner;
    const cost = successfulCost(candidateWinner);
    recommendationReason = `${candidateWinner.configName} meets every gate with savings ${candidateWinner.savingsRatioVsBaseline}${cost === null ? '' : `, cost per completed task ${cost}`} and ${candidateWinner.totalRecoveryRequests} recovery request(s) across ${candidateWinner.outcomeTasks} observed task(s)`;
  }
  const finalVerdicts = verdicts.map((verdict) =>
    verdict.configName === recommended?.configName
      ? {
          ...verdict,
          verdict: 'recommended' as const,
          reasons: [...verdict.reasons, recommendationReason],
        }
      : verdict,
  );

  const featureDecisions: AblationFeatureDecision[] = dataset.configs.map((config) => {
    const verdict = finalVerdicts.find((entry) => entry.configName === config.name);
    if (verdict?.verdict === 'recommended') {
      return {
        feature: config.name,
        decision: 'keep' as const,
        reasons: [`recommended: ${recommendationReason}`],
      };
    }
    if (verdict?.verdict === 'rejected') {
      const recallFailure = verdict.reasons.some((reason) => reason.startsWith('essential recall'));
      return {
        feature: config.name,
        decision: 'remove-from-consideration' as const,
        reasons: [...verdict.reasons],
        ...(recallFailure ? {} : {}),
      };
    }
    return {
      feature: config.name,
      decision: 'keep-as-fallback' as const,
      reasons: [...(verdict?.reasons ?? []), 'qualifies but is not the recommended default'],
    };
  });
  featureDecisions.push({
    feature: 'complexity-estimation',
    decision: 'remove-from-consideration',
    reasons: ['excluded by product decision; validation rejects any config that carries it'],
  });

  const settings = recommended;
  const settingsConfig =
    settings === undefined
      ? undefined
      : dataset.configs.find((config) => config.name === settings.configName);
  return {
    reportVersion: 'tool-selection-ablation.v1',
    ablationId,
    generatedAt,
    observationKind: dataset.observationKind,
    status: dataset.observationKind === 'recorded-live' ? 'live-measured' : 'fixture-provisional',
    dataset: {
      datasetVersion: dataset.datasetVersion,
      sha256: datasetSha256,
      provenance: dataset.provenance,
      baselineConfig: baseline.name,
      configs: dataset.configs,
    },
    targets: dataset.targets,
    aggregates: withSavings,
    verdicts: finalVerdicts,
    featureDecisions,
    settings: {
      recommendedConfig: recommended?.configName ?? null,
      relevanceThreshold: settingsConfig?.settings.relevanceThreshold ?? null,
      tokenBudget: settingsConfig?.settings.tokenBudget ?? null,
      countCap: settingsConfig?.settings.countCap ?? null,
      rationale: recommendationReason,
      provisional: dataset.observationKind === 'fixture',
      sampleTasks: dataset.tasks.length,
    },
    latency: {
      selectionOverheadBudgetMs: dataset.targets.selectionOverheadBudgetMs,
      measuredIn:
        'apps/gateway/test/tool-ablation.test.ts (pure selection/repair overhead over repeated iterations)',
      statement:
        'End-to-end added latency (classifier plus orchestration) is measured by T046 load benchmarks; the gateway harness bounds pure selection overhead against the recorded budget.',
    },
    notes:
      dataset.observationKind === 'fixture'
        ? 'Fixture-derived ablation. Recall and schema-token numbers come from the real selection code over fixture catalogs; outcome labels are fixture observations that demonstrate the gates. Live runs replace them with recorded outcomes before settings are enabled in production.'
        : 'Ablation from recorded live runs.',
  };
}

/** Canonical JSON for an ablation report. */
export function renderAblationJson(report: AblationReport): string {
  return canonicalJson(report);
}

/** Markdown companion for an ablation report. */
export function renderAblationMarkdown(report: AblationReport): string {
  const lines: string[] = [];
  lines.push(`# Tool-selection ablation ${report.ablationId}`);
  lines.push('');
  lines.push(
    `- Status: **${report.status}** (${report.observationKind}); generated at ${report.generatedAt}.`,
  );
  lines.push(
    `- Dataset: ${report.dataset.datasetVersion} (sha256 ${report.dataset.sha256.slice(0, 16)}…); baseline ${report.dataset.baselineConfig}.`,
  );
  lines.push(`- ${report.notes}`);
  lines.push('');
  lines.push('## Aggregates');
  lines.push('');
  lines.push(
    '| Config | Tasks | Min essential recall | Mean recall | Schema tokens | Savings | Repairs | Completion | Recovery | Spend | Cost/success |',
  );
  lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |');
  for (const aggregate of report.aggregates) {
    lines.push(
      `| ${aggregate.configName} | ${aggregate.tasks} | ${aggregate.minEssentialRecall} | ${aggregate.meanEssentialRecall} | ${aggregate.totalSchemaTokens} | ${aggregate.savingsRatioVsBaseline} | ${aggregate.repairPasses} | ${aggregate.completionRate ?? 'n/a'} (${aggregate.completedTasks}/${aggregate.outcomeTasks}) | ${aggregate.totalRecoveryRequests} | ${
        Object.entries(aggregate.spend)
          .map(([currency, amount]) => `${amount} ${currency}`)
          .join(' + ') || 'unknown'
      } | ${
        Object.entries(aggregate.successfulTaskCost)
          .map(([currency, amount]) => `${amount} ${currency}`)
          .join(' + ') || 'n/a'
      } |`,
    );
  }
  lines.push('');
  lines.push('## Verdicts');
  lines.push('');
  for (const verdict of report.verdicts) {
    lines.push(`- **${verdict.configName}** — ${verdict.verdict}: ${verdict.reasons.join('; ')}`);
  }
  lines.push('');
  lines.push('## Feature decisions');
  lines.push('');
  for (const decision of report.featureDecisions) {
    lines.push(`- **${decision.feature}** — ${decision.decision}: ${decision.reasons.join('; ')}`);
  }
  lines.push('');
  lines.push('## Settings');
  lines.push('');
  lines.push(
    `- Recommended config: ${report.settings.recommendedConfig ?? 'none'}${report.settings.provisional ? ' (provisional, fixture-derived)' : ''}.`,
  );
  lines.push(
    `- Relevance threshold: ${report.settings.relevanceThreshold ?? 'n/a'}; token budget: ${report.settings.tokenBudget ?? 'n/a'}; count cap: ${report.settings.countCap ?? 'n/a'}.`,
  );
  lines.push(`- ${report.settings.rationale}`);
  lines.push('');
  lines.push('## Per-task detail');
  lines.push('');
  lines.push(
    '| Task | Config | Essentials | Visible | Recall | Tokens | Passes | Outcome | Omitted |',
  );
  lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- |');
  for (const aggregate of report.aggregates) {
    for (const row of aggregate.rows) {
      lines.push(
        `| ${row.taskId} | ${aggregate.configName} | ${row.visibleEssentials}/${row.essentialCount} | ${row.visibleCount} | ${row.essentialRecall} | ${row.schemaTokens} | ${row.passesUsed ?? '—'} | ${row.completed === null ? 'n/a' : row.completed ? 'completed' : 'failed'} | ${row.omitted.map((entry) => `${entry.id}:${entry.reason}`).join(', ') || '—'} |`,
      );
    }
  }
  lines.push('');
  lines.push('## Latency');
  lines.push('');
  lines.push(
    `- Pure selection overhead budget: ${report.latency.selectionOverheadBudgetMs} ms (measured in ${report.latency.measuredIn}).`,
  );
  lines.push(`- ${report.latency.statement}`);
  lines.push('');
  return lines.join('\n');
}

/** Load the ablation dataset a config names. */
export function loadAblationDataset(
  config: AblationConfigFile,
  configDir: string,
): { ok: true; value: AblationDataset; sha256: string } | { ok: false; errors: ConfigError[] } {
  const datasetPath = resolve(configDir, config.datasetFile);
  let raw: string;
  try {
    raw = readFileSync(datasetPath, 'utf8');
  } catch (error) {
    return {
      ok: false,
      errors: [
        err(
          datasetPath,
          '$',
          `cannot read dataset: ${error instanceof Error ? error.message : String(error)}`,
        ),
      ],
    };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw) as unknown;
  } catch (error) {
    return {
      ok: false,
      errors: [
        err(
          datasetPath,
          '$',
          `invalid JSON: ${error instanceof Error ? error.message : String(error)}`,
        ),
      ],
    };
  }
  const validated = validateAblationDataset(parsed, datasetPath);
  if (!validated.ok) return validated;
  return {
    ok: true,
    value: validated.value,
    sha256: createHash('sha256').update(raw).digest('hex'),
  };
}

/** Load and validate the observations file a config names against its dataset. */
export function loadAblationObservations(
  config: AblationConfigFile,
  dataset: AblationDataset,
  datasetSha256: string,
  configDir: string,
): { ok: true; value: AblationObservations } | { ok: false; errors: ConfigError[] } {
  const observationsPath = resolve(configDir, config.observationsFile);
  let raw: string;
  try {
    raw = readFileSync(observationsPath, 'utf8');
  } catch (error) {
    return {
      ok: false,
      errors: [
        err(
          observationsPath,
          '$',
          `cannot read observations: ${error instanceof Error ? error.message : String(error)}`,
        ),
      ],
    };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw) as unknown;
  } catch (error) {
    return {
      ok: false,
      errors: [
        err(
          observationsPath,
          '$',
          `invalid JSON: ${error instanceof Error ? error.message : String(error)}`,
        ),
      ],
    };
  }
  return validateAblationObservations(parsed, dataset, datasetSha256, observationsPath);
}
