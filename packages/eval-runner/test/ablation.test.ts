// Tool-selection ablation tests (T043). Hand-computed gate behavior on tiny
// inline datasets, validation rules (including the forbidden-feature check),
// determinism, and byte-for-byte regeneration of the committed report.
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import type { ToolDefinition } from '@heimdall/contracts';
import {
  analyzeAblation,
  FORBIDDEN_ABLATION_TERMS,
  loadAblationDataset,
  loadAblationObservations,
  renderAblationJson,
  validateAblationConfig,
  validateAblationDataset,
  validateAblationObservations,
  type AblationDataset,
  type AblationObservations,
  type SelectionObservation,
} from '../src/ablation.js';

const ABLATIONS = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evaluation',
  'ablations',
);

function tool(id: string, essential = false): ToolDefinition {
  return {
    id,
    description: `tool ${id}`,
    inputSchema: { type: 'object', properties: {} },
    sideEffect: 'read',
    version: 'v1',
    essential,
  };
}

interface TinyTask {
  id: string;
  essentials: string[];
  visible: Record<string, string[]>;
  outcomes: Record<string, { completed: boolean; recoveryRequests: number; spend: string }>;
}

function buildDataset(tasks: TinyTask[], configs: string[]): AblationDataset {
  return {
    datasetVersion: 'tiny.v1',
    observationKind: 'fixture',
    provenance: 'tiny inline fixture for gate tests',
    configs: [
      {
        name: 'full-catalog',
        mode: 'passthrough',
        relevanceSource: 'none',
        settings: {},
        description: 'baseline',
      },
      ...configs.map((name) => ({
        name,
        mode: 'select' as const,
        relevanceSource: 'none' as const,
        settings: { relevanceThreshold: 1, tokenBudget: 6000, countCap: 24 },
        description: `config ${name}`,
      })),
    ],
    targets: {
      minEssentialRecall: '1.0',
      minTokenSavingsRatio: '0.1',
      minCompletionRate: '1.0',
      minTasks: 1,
      selectionOverheadBudgetMs: 50,
    },
    tasks: tasks.map((task) => ({
      id: task.id,
      prompt: `do ${task.id}`,
      catalog: [tool('read', true), tool('edit'), tool('bulk_a'), tool('bulk_b')],
      essentialToolIds: task.essentials,
      relevance: {},
      outcomes: Object.fromEntries(
        Object.entries(task.outcomes).map(([config, outcome]) => [
          config,
          {
            completed: outcome.completed,
            recoveryRequests: outcome.recoveryRequests,
            spend: { currency: 'USD', amount: outcome.spend },
          },
        ]),
      ),
    })),
  };
}

function buildObservations(
  dataset: AblationDataset,
  rows: Record<string, Record<string, { visible: string[]; tokens: number }>>,
): AblationObservations {
  const tasks: Record<string, Record<string, SelectionObservation>> = {};
  for (const task of dataset.tasks) {
    const perConfig: Record<string, SelectionObservation> = {};
    for (const config of dataset.configs) {
      const row = rows[task.id]?.[config.name] ?? { visible: [], tokens: 0 };
      perConfig[config.name] = {
        visibleToolIds: row.visible,
        schemaTokens: row.tokens,
        passesUsed: null,
        error: null,
        omitted: [],
      };
    }
    tasks[task.id] = perConfig;
  }
  return {
    observationVersion: 'tool-selection-observations.v1',
    datasetSha256: 'sha-tiny',
    generatedBy: 'test',
    tasks,
  };
}

function analyze(dataset: AblationDataset, observations: AblationObservations) {
  return analyzeAblation({
    ablationId: 'tiny-001',
    dataset,
    observations,
    datasetSha256: 'sha-tiny',
    generatedAt: '2026-09-24T00:00:00.000Z',
  });
}

const ESSENTIALS = ['read'];
const ALL = ['read', 'edit', 'bulk_a', 'bulk_b'];

describe('ablation gate rules', () => {
  it('rejects a poor-recall config even when it saves the most tokens', () => {
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: {
            'full-catalog': ALL,
            'cheap-but-lossy': ['edit', 'bulk_a'],
            'safe-filter': ['read', 'edit'],
          },
          outcomes: {
            'full-catalog': { completed: true, recoveryRequests: 0, spend: '0.20' },
            'cheap-but-lossy': { completed: true, recoveryRequests: 0, spend: '0.02' },
            'safe-filter': { completed: true, recoveryRequests: 0, spend: '0.06' },
          },
        },
      ],
      ['cheap-but-lossy', 'safe-filter'],
    );
    const observations = buildObservations(dataset, {
      t1: {
        'full-catalog': { visible: ALL, tokens: 400 },
        'cheap-but-lossy': { visible: ['edit', 'bulk_a'], tokens: 40 },
        'safe-filter': { visible: ['read', 'edit'], tokens: 120 },
      },
    });
    const report = analyze(dataset, observations);
    const lossy = report.verdicts.find((verdict) => verdict.configName === 'cheap-but-lossy');
    expect(lossy?.verdict).toBe('rejected');
    expect(lossy?.reasons.join(' ')).toContain('essential recall 0.0000');
    // 90% token savings cannot buy past the recall gate.
    expect(
      report.aggregates.find((row) => row.configName === 'cheap-but-lossy')?.savingsRatioVsBaseline,
    ).toBe('0.9000');
    expect(report.settings.recommendedConfig).toBe('safe-filter');
  });

  it('rejects a full-recall config whose observed runs failed tasks', () => {
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: {
            'full-catalog': ALL,
            'recall-ok-but-failed': ['read'],
            works: ['read', 'edit'],
          },
          outcomes: {
            'full-catalog': { completed: true, recoveryRequests: 0, spend: '0.20' },
            'recall-ok-but-failed': { completed: false, recoveryRequests: 2, spend: '0.03' },
            works: { completed: true, recoveryRequests: 0, spend: '0.08' },
          },
        },
      ],
      ['recall-ok-but-failed', 'works'],
    );
    const observations = buildObservations(dataset, {
      t1: {
        'full-catalog': { visible: ALL, tokens: 400 },
        'recall-ok-but-failed': { visible: ['read'], tokens: 50 },
        works: { visible: ['read', 'edit'], tokens: 150 },
      },
    });
    const report = analyze(dataset, observations);
    const failed = report.verdicts.find((verdict) => verdict.configName === 'recall-ok-but-failed');
    expect(failed?.verdict).toBe('rejected');
    expect(failed?.reasons.join(' ')).toContain('completion rate 0.0000');
    expect(report.settings.recommendedConfig).toBe('works');
  });

  it('prefers the baseline when no subset clears the savings bar', () => {
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: {
            'full-catalog': ALL,
            'tiny-saving': ['read', 'edit', 'bulk_a'],
          },
          outcomes: {
            'full-catalog': { completed: true, recoveryRequests: 0, spend: '0.20' },
            'tiny-saving': { completed: true, recoveryRequests: 0, spend: '0.19' },
          },
        },
      ],
      ['tiny-saving'],
    );
    const observations = buildObservations(dataset, {
      t1: {
        'full-catalog': { visible: ALL, tokens: 400 },
        // 2.5% savings, below the 10% bar.
        'tiny-saving': { visible: ['read', 'edit', 'bulk_a'], tokens: 390 },
      },
    });
    const report = analyze(dataset, observations);
    expect(report.settings.recommendedConfig).toBe('full-catalog');
    expect(report.settings.rationale).toContain('baseline preferred');
  });

  it('ranks qualifying configs by cost per completed task before tokens', () => {
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: { 'full-catalog': ALL, lean: ['read'], 'token-cheap': ['read', 'edit'] },
          outcomes: {
            'full-catalog': { completed: true, recoveryRequests: 0, spend: '0.20' },
            lean: { completed: true, recoveryRequests: 0, spend: '0.05' },
            'token-cheap': { completed: true, recoveryRequests: 0, spend: '0.04' },
          },
        },
      ],
      ['lean', 'token-cheap'],
    );
    const observations = buildObservations(dataset, {
      t1: {
        'full-catalog': { visible: ALL, tokens: 400 },
        // token-cheap has fewer tokens but higher successful-task cost.
        lean: { visible: ['read'], tokens: 80 },
        'token-cheap': { visible: ['read', 'edit'], tokens: 60 },
      },
    });
    const report = analyze(dataset, observations);
    expect(report.settings.recommendedConfig).toBe('token-cheap');
    expect(report.settings.rationale).toContain('cost per completed task 0.04');
  });

  it('records complexity as excluded and never compared', () => {
    expect(FORBIDDEN_ABLATION_TERMS).toContain('complexity');
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: { 'full-catalog': ALL, lean: ['read'] },
          outcomes: {
            'full-catalog': { completed: true, recoveryRequests: 0, spend: '0.20' },
            lean: { completed: true, recoveryRequests: 0, spend: '0.05' },
          },
        },
      ],
      ['lean'],
    );
    const report = analyze(
      dataset,
      buildObservations(dataset, {
        t1: {
          'full-catalog': { visible: ALL, tokens: 400 },
          lean: { visible: ['read'], tokens: 80 },
        },
      }),
    );
    expect(report.featureDecisions).toContainEqual(
      expect.objectContaining({
        feature: 'complexity-estimation',
        decision: 'remove-from-consideration',
      }),
    );
  });
});

describe('ablation validation', () => {
  it('rejects excluded feature terms in config names or descriptions', () => {
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: { 'full-catalog': ALL, lean: ['read'] },
          outcomes: {},
        },
      ],
      ['lean'],
    );
    const mutated = {
      ...dataset,
      configs: [
        ...dataset.configs,
        {
          name: 'complexity-probe',
          mode: 'select',
          relevanceSource: 'none',
          settings: {},
          description: 'measures task complexity before selection',
        },
      ],
    };
    const validated = validateAblationDataset(mutated, 'fixture');
    expect(validated.ok).toBe(false);
    if (validated.ok) return;
    expect(validated.errors.some((error) => error.reason.includes('excluded feature term'))).toBe(
      true,
    );
  });

  it('requires essential flags and the essentialToolIds list to agree', () => {
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: { 'full-catalog': ALL, lean: ['read'] },
          outcomes: {},
        },
      ],
      ['lean'],
    );
    const mutated = {
      ...dataset,
      tasks: [{ ...dataset.tasks[0], essentialToolIds: ['edit'] }],
    };
    const validated = validateAblationDataset(mutated, 'fixture');
    expect(validated.ok).toBe(false);
    if (validated.ok) return;
    expect(validated.errors.some((error) => error.reason.includes('essential'))).toBe(true);
  });

  it('rejects observations generated from another dataset or unknown tools', () => {
    const dataset = buildDataset(
      [
        {
          id: 't1',
          essentials: ESSENTIALS,
          visible: { 'full-catalog': ALL, lean: ['read'] },
          outcomes: {},
        },
      ],
      ['lean'],
    );
    const observations = buildObservations(dataset, {
      t1: {
        'full-catalog': { visible: ALL, tokens: 400 },
        lean: { visible: ['read'], tokens: 80 },
      },
    });
    const stale = validateAblationObservations(observations, dataset, 'different-sha', 'obs');
    expect(stale.ok).toBe(false);
    const alien = buildObservations(dataset, {
      t1: {
        'full-catalog': { visible: [...ALL, 'smuggled'], tokens: 400 },
        lean: { visible: ['read'], tokens: 80 },
      },
    });
    const alienValidated = validateAblationObservations(alien, dataset, 'sha-tiny', 'obs');
    expect(alienValidated.ok).toBe(false);
  });
});

describe('committed ablation report regeneration', () => {
  it('reproduces the committed report byte-for-byte', () => {
    const raw = JSON.parse(
      readFileSync(join(ABLATIONS, 'ablation-config.json'), 'utf8'),
    ) as unknown;
    const validated = validateAblationConfig(raw, 'config');
    expect(validated.ok).toBe(true);
    if (!validated.ok) return;
    const dataset = loadAblationDataset(validated.value, ABLATIONS);
    expect(dataset.ok).toBe(true);
    if (!dataset.ok) return;
    const observations = loadAblationObservations(
      validated.value,
      dataset.value,
      dataset.sha256,
      ABLATIONS,
    );
    expect(observations.ok).toBe(true);
    if (!observations.ok) return;
    const report = analyzeAblation({
      ablationId: validated.value.ablationId,
      dataset: dataset.value,
      observations: observations.value,
      datasetSha256: dataset.sha256,
      generatedAt: validated.value.fixedNow as string,
    });
    expect(renderAblationJson(report)).toBe(
      readFileSync(join(ABLATIONS, 'tool-selection-report.json'), 'utf8'),
    );
    // Structural expectations of the fixture: the recommended config wins on
    // successful-task cost, and both rejection paths are exercised.
    expect(report.settings.recommendedConfig).toBe('semantic-filter');
    expect(
      report.verdicts
        .filter((verdict) => verdict.verdict === 'rejected')
        .map((verdict) => verdict.configName)
        .sort(),
    ).toEqual(['deterministic-filter', 'tight-budget']);
    expect(report.status).toBe('fixture-provisional');
  });
});
