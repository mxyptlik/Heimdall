// T049 boot tests: configuration fails clearly, the container-shaped startup
// serves a keyless example (route-only, no provider keys), metrics stay
// redacted over HTTP, and SIGTERM drains with a recorded outcome.
//
// These tests spawn the built entrypoint (apps/gateway/dist/main.js), so run
// `pnpm typecheck` first (CI does). PostgreSQL scenarios require
// TEST_DATABASE_URL.
import { spawn, type ChildProcess } from 'node:child_process';
import { existsSync } from 'node:fs';
import { createServer } from 'node:net';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { databaseUrlFor, recreateDatabase } from './helpers/pg-test.js';
import pg from 'pg';
import { formatConfigErrors, loadConfig } from '../src/platform/config.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..', '..', '..');
const MAIN = join(HERE, '..', 'dist', 'main.js');
const MIGRATIONS_DIR = join(HERE, '..', 'migrations');
const TEST_DB = 'heimdall_test_boot';

function baseEnv(): Record<string, string> {
  return {
    ...(process.env as Record<string, string>),
    DATABASE_URL: databaseUrlFor(DB_URL as string, TEST_DB),
    HEIMDALL_JUDGE: 'unavailable',
    HEIMDALL_ALLOW_FIXTURE: 'true',
    // Password auth is enabled by default and fails closed without a challenge
    // secret. This is a test fixture value, not a secret, and the length is the
    // point: the validation is deliberately not weakened to make the boot pass.
    HEIMDALL_AUTH_CHALLENGE_SECRET: 'test-challenge-secret-0123456789abcdef',
  };
}

async function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      if (address === null || typeof address === 'string') {
        reject(new Error('no port'));
        return;
      }
      const { port } = address;
      server.close(() => resolve(port));
    });
    server.on('error', reject);
  });
}

interface RunResult {
  readonly code: number | null;
  readonly stdout: string;
  readonly stderr: string;
}

function runNode(
  args: string[],
  env: Record<string, string>,
  timeoutMs = 60000,
): Promise<RunResult> {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [MAIN, ...args], { env, cwd: ROOT });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk: Buffer) => (stdout += chunk.toString('utf8')));
    child.stderr.on('data', (chunk: Buffer) => (stderr += chunk.toString('utf8')));
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error(`node ${args.join(' ')} timed out`));
    }, timeoutMs);
    child.on('error', reject);
    child.on('exit', (code) => {
      clearTimeout(timer);
      resolve({ code, stdout, stderr });
    });
  });
}

async function waitForReady(port: number, timeoutMs = 20000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health/ready`);
      if (response.status === 200) return;
    } catch {
      // not listening yet
    }
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  throw new Error('gateway did not become ready');
}

describe('configuration validation', () => {
  it('names every missing required value and no secret', () => {
    const result = loadConfig({});
    expect(result.ok).toBe(false);
    const fields = result.errors.map((error) => error.field);
    expect(fields).toContain('DATABASE_URL');
    expect(fields).toContain('JEV_API_KEY');
    expect(fields).toContain('HEIMDALL_CLASSIFIER_REGIONS');
    expect(fields).toContain('HEIMDALL_CLASSIFIER_PROVIDERS');
    const message = formatConfigErrors(result.errors);
    expect(message).toContain('invalid configuration:');
    expect(message).toContain('DATABASE_URL');
  });

  it('accepts an explicit unavailable-judge configuration and validates numbers', () => {
    const ok = loadConfig({
      DATABASE_URL: 'postgresql://postgres@127.0.0.1:5434/heimdall_test',
      HEIMDALL_JUDGE: 'unavailable',
      HEIMDALL_AUTH_CHALLENGE_SECRET: 'test-secret-that-is-at-least-thirty-two-characters',
      HEIMDALL_RETENTION_USAGE_DAYS: '30',
    });
    expect(ok.ok).toBe(true);
    expect(ok.value?.retention.usageDays).toBe(30);
    expect(ok.value?.judge.mode).toBe('unavailable');
    expect(ok.value?.operatorBootstrapEmails).toEqual(['favoursam49@gmail.com']);

    const bad = loadConfig({
      DATABASE_URL: 'postgresql://postgres@127.0.0.1:5434/heimdall_test',
      HEIMDALL_JUDGE: 'unavailable',
      HEIMDALL_AUTH_CHALLENGE_SECRET: 'test-secret-that-is-at-least-thirty-two-characters',
      PORT: 'not-a-port',
      HEIMDALL_RETENTION_USAGE_DAYS: '0',
    });
    expect(bad.ok).toBe(false);
    expect(bad.errors.map((error) => error.field)).toEqual(
      expect.arrayContaining(['PORT', 'HEIMDALL_RETENTION_USAGE_DAYS']),
    );
  });

  it('allows the founder bootstrap email list to be disabled or replaced explicitly', () => {
    const disabled = loadConfig({
      DATABASE_URL: 'postgresql://postgres@127.0.0.1:5434/heimdall_test',
      HEIMDALL_JUDGE: 'unavailable',
      HEIMDALL_AUTH_CHALLENGE_SECRET: 'test-secret-that-is-at-least-thirty-two-characters',
      HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS: '',
    });
    expect(disabled.value?.operatorBootstrapEmails).toEqual([]);
    const replaced = loadConfig({
      DATABASE_URL: 'postgresql://postgres@127.0.0.1:5434/heimdall_test',
      HEIMDALL_JUDGE: 'unavailable',
      HEIMDALL_AUTH_CHALLENGE_SECRET: 'test-secret-that-is-at-least-thirty-two-characters',
      HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS: ' Admin@Example.test,second@example.test ',
    });
    expect(replaced.value?.operatorBootstrapEmails).toEqual([
      'admin@example.test',
      'second@example.test',
    ]);
  });

  // Spawning a node process and waiting for it to exit needs headroom under
  // parallel load; the assertion is the exit code and stderr, not the timing.
  it('fails the process clearly when required configuration is missing', async () => {
    const env = { ...(process.env as Record<string, string>) };
    delete env['DATABASE_URL'];
    delete env['JEV_API_KEY'];
    const result = await runNode(['serve'], env);
    expect(result.code).toBe(1);
    expect(result.stderr).toContain('invalid configuration:');
    expect(result.stderr).toContain('DATABASE_URL');
    expect(result.stderr).not.toContain('at Object.');
  }, 30_000);
});

describePg('container-shaped startup (PostgreSQL)', () => {
  let adminPool: pg.Pool;
  let child: ChildProcess | null = null;
  let port = 0;
  let apiKey = '';

  beforeAll(async () => {
    expect(existsSync(MAIN), 'dist/main.js must exist; run pnpm typecheck first').toBe(true);
    adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, TEST_DB);
    } finally {
      await adminPool.end();
    }
    const pool = createPool(databaseUrlFor(DB_URL as string, TEST_DB), 2);
    await migrateDatabase(pool, MIGRATIONS_DIR);
    await pool.end();

    const bootstrap = await runNode(['bootstrap-example'], baseEnv());
    expect(bootstrap.code).toBe(0);
    const match = /HEIMDALL_EXAMPLE_API_KEY=(\S+)/.exec(bootstrap.stdout);
    expect(match).not.toBeNull();
    apiKey = match?.[1] as string;
  }, 90000);

  afterAll(async () => {
    if (child && child.exitCode === null) child.kill('SIGKILL');
  });

  it('serves a keyless example and drains on SIGTERM with redacted metrics', async () => {
    port = await freePort();
    const env = { ...baseEnv(), PORT: String(port), HEIMDALL_HOST: '127.0.0.1' };
    child = spawn(process.execPath, [MAIN, 'serve'], { env, cwd: ROOT });
    let stdout = '';
    let stderr = '';
    child.stdout?.on('data', (chunk: Buffer) => (stdout += chunk.toString('utf8')));
    child.stderr?.on('data', (chunk: Buffer) => (stderr += chunk.toString('utf8')));

    await waitForReady(port);

    const route = await fetch(`http://127.0.0.1:${port}/v1/routes`, {
      method: 'POST',
      headers: { authorization: `Bearer ${apiKey}`, 'content-type': 'application/json' },
      body: JSON.stringify({
        applicationProfile: 'coding-agent',
        policyRef: 'pol_example00001',
        messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
      }),
    });
    expect(route.status).toBe(200);
    const body = (await route.json()) as { candidateId?: string; decisionId?: string };
    expect(body.decisionId).toMatch(/^dec_/);
    expect(body.candidateId).toBeTruthy();

    const metrics = await fetch(`http://127.0.0.1:${port}/metrics`);
    expect(metrics.status).toBe(200);
    const metricsText = await metrics.text();
    expect(metricsText).toContain('heimdall_http_requests_total');
    expect(metricsText).toContain('heimdall_readiness_checks_total');
    // Redaction: no key material, no database URL, no tenant ids in metrics.
    expect(metricsText).not.toContain(apiKey);
    expect(metricsText).not.toContain(TEST_DB);
    expect(metricsText).not.toContain('ten_example00001');

    const exit = new Promise<number | null>((resolve) => child?.on('exit', resolve));
    if (process.platform === 'win32') {
      // Windows cannot deliver SIGTERM to a child (kill terminates the
      // process), so the drain path is covered by the in-process test below
      // and by Linux CI. Here we only verify the process was healthy.
      child.kill('SIGKILL');
      await exit;
    } else {
      child.kill('SIGTERM');
      const code = await exit;
      expect(code).toBe(0);
      expect(stdout).toContain('shutdown drained');
      expect(stderr).not.toContain('shutdown forced');
    }
  }, 60000);

  it('drains in-process with a recorded outcome (cross-platform)', async () => {
    const drainPort = await freePort();
    const loaded = loadConfig({
      ...baseEnv(),
      PORT: String(drainPort),
      HEIMDALL_HOST: '127.0.0.1',
    });
    expect(loaded.ok).toBe(true);
    const { startGateway } = await import('../src/main.js');
    const started = await startGateway(loaded.value as never);
    const health = await fetch(`http://127.0.0.1:${drainPort}/health/ready`);
    expect(health.status).toBe(200);
    const code = await started.shutdown('SIGTERM');
    expect(code).toBe(0);
    expect(started.metrics.value('heimdall_shutdown_total', { outcome: 'drained' })).toBe(1);
    expect(
      started.metrics.value('heimdall_catalog_lease_total', { operation: 'release', result: 'ok' }),
    ).toBe(1);
  }, 60000);
});
