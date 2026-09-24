// Gateway composition root (T049): validated configuration, migrations,
// stores, catalog maintenance lease, redacted metrics, HTTP server, and
// graceful shutdown. The T001 scaffold stub is replaced by a real entrypoint:
// `serve` (default), `migrate`, and `bootstrap-example`.
//
// Startup is explicit: missing required configuration fails with a clear list
// and exit 1; the judge is chosen by configuration (never silently degraded);
// fixture catalog data is only usable with HEIMDALL_ALLOW_FIXTURE=true.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { CandidateProfile, PolicyRule, TenantId } from '@heimdall/contracts';
import { createPool } from './platform/db.js';
import { migrateDatabase } from './platform/migrate.js';
import { formatConfigErrors, loadConfig, type GatewayConfig } from './platform/config.js';
import { createMetricsRegistry, type MetricsRegistry } from './platform/metrics.js';
import { createGatewayServer } from './http/server.js';
import {
  createFeatureCache,
  type FeatureBundle,
  type JudgeFn,
} from './modules/understanding/public.js';
import { createJevAdapter } from './modules/understanding/adapters/jev.js';
import { createAccessStore } from './modules/access/adapters/postgres.js';
import { createCatalogStore, publishStagedCatalog } from './modules/catalog/public.js';
import { createFeedbackStore } from './modules/feedback/public.js';
import { PLATFORM_TENANT } from './modules/routing/public.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const MIGRATIONS_DIR = join(HERE, '..', 'migrations');
const REPO_ROOT = join(HERE, '..', '..', '..');
export const EXAMPLE_TENANT = 'ten_example00001' as TenantId;
export const EXAMPLE_POLICY = 'pol_example00001';
export const EXAMPLE_SNAPSHOT = 'rev_example00001';

export function gatewayVersion(): string {
  return '1.0.0';
}

/** Explicitly unavailable judge: routes degrade safely instead of guessing. */
export const unavailableJudge: JudgeFn = async () => ({
  ok: false,
  error: {
    code: 'CLASSIFIER_UNAVAILABLE',
    message: 'judge disabled by configuration (HEIMDALL_JUDGE=unavailable)',
    retryable: true,
  },
});

function examplePolicy(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'example-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

function loadExampleCatalog(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(REPO_ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}

/**
 * Resolve ranking inputs for a catalog record. Fixture records (development
 * examples only, gated by HEIMDALL_ALLOW_FIXTURE) use the documented example
 * numbers. Non-fixture records need measured evidence (the T033/T041 wiring)
 * and are left unresolved until then — never guessed — and counted.
 */
function candidateInputResolver(config: GatewayConfig, metrics: MetricsRegistry) {
  return (record: CandidateProfile) => {
    if (record.fixture && config.allowFixture) {
      return {
        costs: {
          expectedCost: { currency: 'USD', amount: '0.10' },
          qualityLowerBound: '0.9',
          successRate: '0.999',
        },
        measurements: { qualityLowerBound: '0.9', successRate: '0.999', p99Ms: 100 },
      };
    }
    metrics.increment('heimdall_candidates_unresolved_total');
    return undefined;
  };
}

function buildJudge(config: GatewayConfig): { judge: JudgeFn; judgeVersion: string } {
  if (config.judge.mode === 'jev') {
    const adapter = createJevAdapter({
      apiKey: config.judge.apiKey as string,
      ...(config.judge.model === undefined ? {} : { model: config.judge.model }),
    });
    return { judge: adapter.judge, judgeVersion: `jev:${adapter.pinnedModel}` };
  }
  return { judge: unavailableJudge, judgeVersion: 'unavailable:v1' };
}

export interface StartedGateway {
  readonly config: GatewayConfig;
  readonly metrics: MetricsRegistry;
  readonly address: string;
  readonly shutdown: (signal: string) => Promise<number>;
}

/** Compose and start the gateway. Throws only on unrecoverable startup errors. */
export async function startGateway(config: GatewayConfig): Promise<StartedGateway> {
  const metrics = createMetricsRegistry();
  metrics.setGauge('heimdall_build_info', 1, { version: '1' });
  const pool = createPool(config.databaseUrl, 8);
  if (config.autoMigrate) await migrateDatabase(pool, MIGRATIONS_DIR);

  const access = createAccessStore(pool);
  const catalog = createCatalogStore(pool);
  const feedback = createFeedbackStore(pool);
  const cache = createFeatureCache<FeatureBundle>({
    maxEntries: 1000,
    maxBytes: 16 << 20,
    ttlMs: 60000,
  });
  const { judge, judgeVersion } = buildJudge(config);

  // Catalog maintenance lease: exactly one instance owns refresh work; losing
  // the race is normal and recorded.
  const lease = await catalog
    .acquireRefreshLease(
      config.catalogLease.scope,
      config.catalogLease.owner,
      config.catalogLease.ttlMs,
      Date.now(),
    )
    .catch(() => false);
  metrics.increment('heimdall_catalog_lease_total', {
    operation: 'acquire',
    result: lease ? 'ok' : 'held',
  });

  const app = await createGatewayServer({
    routeDeps: {
      stores: {
        verifyApiKey: (key: string) => access.verifyApiKey(key),
        getPolicy: (tenant: TenantId, version: string) =>
          access.getPolicy(tenant, version as never),
        latestPolicyVersion: (tenant: TenantId) => access.latestPolicyVersion(tenant),
        getActiveSnapshot: () => catalog.getActiveSnapshot(),
      },
      cache,
      judge,
      judgeVersion,
      classifierEndpoints: {
        regions: [...config.judge.classifierRegions],
        providers: [...config.judge.classifierProviders],
      },
      estimateTokens: (text: string) => Math.ceil(text.length / 4),
      estimateToolTokens: (definition: unknown) => JSON.stringify(definition).length,
      resolveCandidateInputs: candidateInputResolver(config, metrics),
      allowFixture: config.allowFixture,
      ...(config.classifierBudgetMs === undefined
        ? {}
        : { classifierBudgetMs: config.classifierBudgetMs }),
    },
    feedbackStore: feedback,
    metrics,
  });

  const address = await app.listen({ host: config.host, port: config.port });
  let stopped = false;
  const shutdown = async (signal: string): Promise<number> => {
    if (stopped) return 0;
    stopped = true;
    metrics.increment('heimdall_shutdown_total', { outcome: 'signal' });
    // eslint-disable-next-line no-console
    console.log(`heimdall gateway: received ${signal}, draining`);
    let code = 0;
    const forced = new Promise<never>((_, reject) =>
      setTimeout(() => reject(new Error('grace period elapsed')), config.shutdownGraceMs),
    );
    try {
      await Promise.race([app.close(), forced]);
      metrics.increment('heimdall_shutdown_total', { outcome: 'drained' });
      // eslint-disable-next-line no-console
      console.log('heimdall gateway: shutdown drained');
    } catch {
      code = 1;
      metrics.increment('heimdall_shutdown_total', { outcome: 'forced' });
      // eslint-disable-next-line no-console
      console.error(
        `heimdall gateway: shutdown forced after ${config.shutdownGraceMs} ms; in-flight work recorded as cancelled`,
      );
    }
    await catalog
      .releaseRefreshLease(config.catalogLease.scope, config.catalogLease.owner)
      .then(() =>
        metrics.increment('heimdall_catalog_lease_total', { operation: 'release', result: 'ok' }),
      )
      .catch(() =>
        metrics.increment('heimdall_catalog_lease_total', {
          operation: 'release',
          result: 'failed',
        }),
      );
    await pool.end().catch(() => undefined);
    return code;
  };

  // eslint-disable-next-line no-console
  console.log(
    `heimdall gateway: listening on ${address} (judge=${config.judge.mode}, fixtures=${config.allowFixture ? 'enabled' : 'disabled'}, migrate=${config.autoMigrate ? 'auto' : 'manual'})`,
  );
  return { config, metrics, address, shutdown };
}

/** Seed the example tenant, policy, and fixture catalog; print the key once. */
export async function bootstrapExample(config: GatewayConfig): Promise<string> {
  if (!config.allowFixture) {
    throw new Error(
      'bootstrap-example requires HEIMDALL_ALLOW_FIXTURE=true (fixture catalog data is development-only)',
    );
  }
  const pool = createPool(config.databaseUrl, 4);
  try {
    if (config.autoMigrate) await migrateDatabase(pool, MIGRATIONS_DIR);
    const access = createAccessStore(pool);
    await access.publishPolicy(
      PLATFORM_TENANT as TenantId,
      'pol_platform0001',
      examplePolicy(),
      true,
    );
    await access.publishPolicy(EXAMPLE_TENANT, EXAMPLE_POLICY, examplePolicy(), true);
    const catalog = createCatalogStore(pool);
    const published = await publishStagedCatalog(catalog, loadExampleCatalog(), {
      snapshotId: EXAMPLE_SNAPSHOT,
      allowFixture: true,
      createdAt: new Date().toISOString(),
    });
    if (!published.ok) throw new Error(`catalog bootstrap failed: ${published.error.message}`);
    const issued = await access.issueApiKey(EXAMPLE_TENANT, 'example', false);
    if (!issued.ok) throw new Error(`key issuance failed: ${issued.error.message}`);
    return issued.value.key;
  } finally {
    await pool.end().catch(() => undefined);
  }
}

function fail(message: string): never {
  // eslint-disable-next-line no-console
  console.error(message);
  process.exit(1);
}

export async function main(
  argv: string[] = process.argv.slice(2),
  env: Record<string, string | undefined> = process.env,
): Promise<void> {
  const command = argv[0] ?? 'serve';
  const loaded = loadConfig(env);
  if (!loaded.ok || loaded.value === undefined) {
    fail(formatConfigErrors(loaded.errors));
  }
  const config = loaded.value;

  if (command === 'migrate') {
    const pool = createPool(config.databaseUrl, 2);
    try {
      await migrateDatabase(pool, MIGRATIONS_DIR);
      // eslint-disable-next-line no-console
      console.log('heimdall gateway: migrations applied');
    } finally {
      await pool.end().catch(() => undefined);
    }
    return;
  }

  if (command === 'bootstrap-example') {
    const key = await bootstrapExample(config);
    // The key is printed exactly once for the operator to capture; it is
    // never logged by the server and never written to disk.
    // eslint-disable-next-line no-console
    console.log(`HEIMDALL_EXAMPLE_API_KEY=${key}`);
    return;
  }

  if (command !== 'serve')
    fail(`unknown command ${JSON.stringify(command)} (serve, migrate, bootstrap-example)`);

  const started = await startGateway(config);
  const onSignal = (signal: string) => {
    void started.shutdown(signal).then((code) => {
      process.exit(code);
    });
  };
  process.on('SIGTERM', () => onSignal('SIGTERM'));
  process.on('SIGINT', () => onSignal('SIGINT'));
}

if (process.argv[1]?.endsWith('main.js')) {
  void main().catch((error: unknown) => {
    fail(error instanceof Error ? error.message : String(error));
  });
}
