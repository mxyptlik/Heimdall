// Launch-gate tests (T045). The committed gate file must be complete (no
// unset required values), the sample-size requirement must match its recorded
// inputs, intervals and verdicts are hand-verified, and the three committed
// reports (pass, insufficient-power, fail) are byte-pinned.
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import {
  evaluateGates,
  loadGateFile,
  loadGateMeasurement,
  pairedDifferenceLowerBound,
  renderGateReportJson,
  sampleSizeForPairedDifference,
  validateGateFile,
  validateGateMeasurement,
  validateGatesConfig,
  type GateFile,
  type GateMeasurement,
  type GateReport,
} from '../src/gates.js';

const GATES_DIR = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evaluation',
  'gates',
);

function readJson<T>(name: string): T {
  return JSON.parse(readFileSync(join(GATES_DIR, name), 'utf8')) as T;
}

function loadConfig(name: string) {
  const raw = readJson<unknown>(name);
  const config = validateGatesConfig(raw, name);
  if (!config.ok) throw new Error(`${name} invalid`);
  return config.value;
}

function loadPair(configName: string): { gateFile: GateFile; measurement: GateMeasurement } {
  const config = loadConfig(configName);
  const gateFile = loadGateFile(config, GATES_DIR);
  if (!gateFile.ok) throw new Error('gate file invalid');
  const measurement = loadGateMeasurement(config, GATES_DIR);
  if (!measurement.ok) throw new Error('measurement invalid');
  return { gateFile: gateFile.value, measurement: measurement.value };
}

const NOW = '2026-09-24T00:00:00.000Z';

describe('gate file completeness', () => {
  it('accepts the committed gate file and derives every requirement mechanically', () => {
    const gateFile = readJson<unknown>('launch-gates.v1.json');
    const validated = validateGateFile(gateFile, 'launch-gates.v1.json');
    expect(validated.ok).toBe(true);
    if (!validated.ok) return;
    for (const profile of Object.values(validated.value.profiles)) {
      // No unset required value: the derivation and every numeric field exist.
      expect(profile.quality.derivation.length).toBeGreaterThan(0);
      expect(Number(profile.quality.nonInferiorityMargin)).toBeGreaterThan(0);
      expect(profile.quality.minPairedTasks).toBeGreaterThan(0);
    }
  });

  it('rejects a gate file with a missing required value or an unsupported power', () => {
    const gateFile = readJson<Record<string, unknown>>('launch-gates.v1.json');
    const missing = structuredClone(gateFile) as Record<string, unknown>;
    const profiles = missing['profiles'] as Record<string, Record<string, unknown>>;
    delete (profiles['coding-agent']?.['latency'] as Record<string, unknown>)['maxMs'];
    const missingResult = validateGateFile(missing, 'missing');
    expect(missingResult.ok).toBe(false);
    if (missingResult.ok) return;
    expect(missingResult.errors.map((error) => error.field)).toContain(
      'profiles.coding-agent.latency.maxMs',
    );

    const badPower = structuredClone(gateFile) as Record<string, unknown>;
    const badProfiles = badPower['profiles'] as Record<string, Record<string, unknown>>;
    (badProfiles['coding-agent']?.['quality'] as Record<string, unknown>)['power'] = '0.75';
    const powerResult = validateGateFile(badPower, 'power');
    expect(powerResult.ok).toBe(false);
  });
});

describe('sample-size plan consistency', () => {
  it('matches every profile minPairedTasks to its recorded inputs', () => {
    const validated = validateGateFile(readJson<unknown>('launch-gates.v1.json'), 'gates');
    if (!validated.ok) throw new Error('gate file invalid');
    for (const [name, profile] of Object.entries(validated.value.profiles)) {
      const computed = sampleSizeForPairedDifference({
        margin: profile.quality.nonInferiorityMargin,
        discordanceAssumption: profile.quality.discordanceAssumption,
        confidence: profile.quality.confidence,
        power: profile.quality.power,
      });
      expect(computed, `profile ${name}`).toBe(profile.quality.minPairedTasks);
    }
    // Hand-checked anchor: margin 0.03, discordance 0.15, one-sided 95%, power 0.80.
    expect(
      sampleSizeForPairedDifference({
        margin: '0.03',
        discordanceAssumption: '0.15',
        confidence: '0.95',
        power: '0.80',
      }),
    ).toBe(1031);
  });
});

describe('paired difference interval', () => {
  it('reproduces hand-computed lower bounds', () => {
    expect(pairedDifferenceLowerBound(40, 55, 1100, '0.95')).toBe('-0.000923');
    expect(pairedDifferenceLowerBound(80, 40, 1100, '0.95')).toBe('-0.052644');
    // No discordant pairs: zero difference, zero variance.
    expect(pairedDifferenceLowerBound(0, 0, 500, '0.95')).toBe('0.000000');
  });
});

describe('mechanical gate evaluation', () => {
  it('passes the passing fixture with every gate', () => {
    const { gateFile, measurement } = loadPair('gates-config.json');
    const report = evaluateGates({ gateFile, measurement, generatedAt: NOW });
    expect(report.overall.status).toBe('pass');
    expect(report.overall.productionClaimBlocked).toBe(false);
    expect(report.gates.map((gate) => gate.status)).toEqual([
      'pass',
      'pass',
      'pass',
      'pass',
      'pass',
      'pass',
    ]);
    expect(report.stopping.stop).toBe(false);
  });

  it('blocks production claims on insufficient power while development continues', () => {
    const { gateFile, measurement } = loadPair('gates-config-underpowered.json');
    const report = evaluateGates({ gateFile, measurement, generatedAt: NOW });
    expect(report.overall.status).toBe('insufficient-power');
    expect(report.overall.productionClaimBlocked).toBe(true);
    expect(report.overall.statement).toContain('Development continues');
    const statuses = Object.fromEntries(report.gates.map((gate) => [gate.gate, gate.status]));
    expect(statuses['quality']).toBe('insufficient-power');
    expect(statuses['reliability']).toBe('insufficient-power');
    expect(statuses['toolRecall']).toBe('insufficient-power');
    expect(statuses['noRoute']).toBe('insufficient-power');
    expect(statuses['cost']).toBe('pass');
  });

  it('fails every gate on the failing fixture and triggers the stopping rule', () => {
    const { gateFile, measurement } = loadPair('gates-config-failing.json');
    const report = evaluateGates({ gateFile, measurement, generatedAt: NOW });
    expect(report.overall.status).toBe('fail');
    expect(report.overall.productionClaimBlocked).toBe(true);
    expect(report.gates.map((gate) => gate.status)).toEqual([
      'fail',
      'fail',
      'fail',
      'fail',
      'fail',
      'fail',
    ]);
    expect(report.stopping.stop).toBe(true);
    expect(report.stopping.reasons.join(' ')).toContain('spend');
    expect(report.stopping.reasons.join(' ')).toContain('quality lower bound');
  });

  it('refuses unknown profiles and mismatched baselines', () => {
    const { gateFile, measurement } = loadPair('gates-config.json');
    expect(() =>
      evaluateGates({
        gateFile,
        measurement: { ...measurement, profile: 'unknown-profile' },
        generatedAt: NOW,
      }),
    ).toThrow(/no profile/);
    expect(() =>
      evaluateGates({
        gateFile,
        measurement: { ...measurement, baselineKind: 'cheapest-eligible' },
        generatedAt: NOW,
      }),
    ).toThrow(/does not match the gate baseline/);
  });
});

describe('measurement validation', () => {
  it('rejects impossible counts', () => {
    const measurement = readJson<Record<string, unknown>>('measurement-fixture.v1.json');
    const badDiscordant = structuredClone(measurement);
    (badDiscordant['quality'] as Record<string, unknown>)['baselineOnlySuccesses'] = 2000;
    const discordantResult = validateGateMeasurement(badDiscordant, 'm');
    expect(discordantResult.ok).toBe(false);
    if (discordantResult.ok) return;
    expect(discordantResult.errors.map((error) => error.field)).toContain('quality');

    const badReliability = structuredClone(measurement);
    (badReliability['reliability'] as Record<string, unknown>)['successes'] = 999999;
    const reliabilityResult = validateGateMeasurement(badReliability, 'm');
    expect(reliabilityResult.ok).toBe(false);
  });
});

describe('committed report regeneration', () => {
  const cases: { config: string; reportBase: string }[] = [
    { config: 'gates-config.json', reportBase: 'gate-report' },
    { config: 'gates-config-underpowered.json', reportBase: 'gate-report-underpowered' },
    { config: 'gates-config-failing.json', reportBase: 'gate-report-failing' },
  ];
  for (const { config, reportBase } of cases) {
    it(`reproduces ${reportBase}.json byte-for-byte`, () => {
      const { gateFile, measurement } = loadPair(config);
      const report: GateReport = evaluateGates({ gateFile, measurement, generatedAt: NOW });
      expect(renderGateReportJson(report)).toBe(
        readFileSync(join(GATES_DIR, `${reportBase}.json`), 'utf8'),
      );
    });
  }
});
