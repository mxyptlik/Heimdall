// CLI parsing and credential-gating tests (T041). process.exit paths stay
// untested by construction; everything assertable is pure.
import { describe, expect, it } from 'vitest';
import { parseArgs, resolveLiveCreds } from '../src/cli.js';

describe('parseArgs', () => {
  it('parses a full run invocation', () => {
    expect(
      parseArgs(['run', '--config', 'run.json', '--allow-test', 'final gate', '--live']),
    ).toEqual({
      ok: true,
      command: 'run',
      args: { configPath: 'run.json', allowTestReason: 'final gate', live: true },
    });
  });

  it('parses a calibrate invocation', () => {
    expect(parseArgs(['calibrate', '--config', 'calibration.json'])).toEqual({
      ok: true,
      command: 'calibrate',
      args: { configPath: 'calibration.json' },
    });
  });

  it('rejects missing commands, configs, reasons, and unknown flags', () => {
    expect(parseArgs([]).ok).toBe(false);
    expect(parseArgs(['plan']).ok).toBe(false);
    expect(parseArgs(['run', '--live']).ok).toBe(false);
    expect(parseArgs(['run', '--config', 'run.json', '--allow-test', '  ']).ok).toBe(false);
    expect(parseArgs(['run', '--config', 'run.json', '--explode']).ok).toBe(false);
    // Run-only flags are not silently accepted by calibrate.
    expect(parseArgs(['calibrate', '--config', 'c.json', '--live']).ok).toBe(false);
    expect(parseArgs(['calibrate', '--config', 'c.json', '--allow-test', 'x']).ok).toBe(false);
  });
});

describe('resolveLiveCreds', () => {
  it('returns values only when both names resolve', () => {
    expect(resolveLiveCreds({})).toEqual({
      ok: false,
      missing: ['HEIMDALL_BASE_URL', 'HEIMDALL_API_KEY'],
    });
    expect(resolveLiveCreds({ HEIMDALL_BASE_URL: 'https://x' })).toEqual({
      ok: false,
      missing: ['HEIMDALL_API_KEY'],
    });
    const resolved = resolveLiveCreds({ HEIMDALL_BASE_URL: 'https://x', HEIMDALL_API_KEY: 'k' });
    expect(resolved).toEqual({ ok: true, value: { baseUrl: 'https://x', apiKey: 'k' } });
  });

  it('never reports values, only names', () => {
    const resolved = resolveLiveCreds({ HEIMDALL_BASE_URL: '', HEIMDALL_API_KEY: '' });
    expect(resolved).toEqual({ ok: false, missing: ['HEIMDALL_BASE_URL', 'HEIMDALL_API_KEY'] });
    expect(JSON.stringify(resolved)).not.toContain('secret-value');
  });
});
