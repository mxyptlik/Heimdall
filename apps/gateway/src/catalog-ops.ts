// Real-catalog operations for the composition root (CAT-05, 2026-12-20).
//
// `catalog-sync` fetches OpenRouter's public model list, maps exactly the reviewed
// shortlist (data/catalog/shortlist.v1.json) and prints what it found. With
// `--publish` it activates the result as a new snapshot; without it nothing is
// written. Changed prices or capabilities against the active snapshot are
// quarantined unless the operator passes `--approve "<reason>"`.
//
// `bootstrap-pilot` publishes a real (non-fixture) platform and pilot-tenant policy
// that allows OpenRouter serving, sets the shortlist's baseline model as the quality
// reference, caps pilot spend, and issues one API key.
//
// Kept out of main.ts so the composition root does not keep growing.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { validatorFor, type PolicyRule, type TenantId } from '@heimdall/contracts';
import { createPool } from './platform/db.js';
import { migrateDatabase } from './platform/migrate.js';
import type { GatewayConfig } from './platform/config.js';
import { createAccessStore } from './modules/access/adapters/postgres.js';
import {
  candidateIdFor,
  createCatalogStore,
  ingestCatalog,
  OPENROUTER_PROVIDER,
  OPENROUTER_REGION,
  publishStagedCatalog,
} from './modules/catalog/public.js';
import {
  PLATFORM_TENANT,
  validateShortlistManifest,
  type ShortlistManifest,
} from './modules/routing/public.js';

export const PILOT_TENANT = 'ten_pilot0000001' as TenantId;
export const PILOT_POLICY = 'pol_pilot0000001';
export const PILOT_PLATFORM_POLICY = 'pol_platform0002';
/** Pilot spend cap decided by the founder on 2026-12-20. */
export const PILOT_HARD_CAP_USD = '25.00';
/** Tolerated quality regression from the baseline model for ordinary work. */
export const PILOT_MAX_REGRESSION = '0.08';

export function shortlistPath(repoRoot: string): string {
  return join(repoRoot, 'data', 'catalog', 'shortlist.v1.json');
}

/** Load and validate the reviewed shortlist; throws with every problem listed. */
export function loadShortlist(repoRoot: string): ShortlistManifest {
  const raw: unknown = JSON.parse(readFileSync(shortlistPath(repoRoot), 'utf8'));
  const errors = validateShortlistManifest(raw);
  if (errors.length > 0) throw new Error(`invalid shortlist manifest: ${errors.join('; ')}`);
  return raw as ShortlistManifest;
}

/** The real pilot policy. Classifier egress must name Jev's actual endpoint metadata. */
export function pilotPolicy(manifest: ShortlistManifest, config: GatewayConfig): PolicyRule {
  const classifierRegions = [...config.judge.classifierRegions];
  const classifierProviders = [...config.judge.classifierProviders];
  if (classifierRegions.length === 0 || classifierProviders.length === 0) {
    throw new Error(
      'bootstrap-pilot needs HEIMDALL_CLASSIFIER_REGIONS and HEIMDALL_CLASSIFIER_PROVIDERS (Jev endpoint metadata)',
    );
  }
  if (manifest.baselineModel === undefined) {
    throw new Error('shortlist manifest has no baselineModel to anchor quality floors');
  }
  const rule: unknown = {
    allowlist: [],
    quality: {
      reference: candidateIdFor(manifest.baselineModel),
      maxRegression: PILOT_MAX_REGRESSION,
    },
    latency: { maxP99Ms: 300000 },
    reliability: { minSuccessRate: '0.95' },
    riskMinimum: 'standard',
    egress: { regions: [OPENROUTER_REGION], providers: [OPENROUTER_PROVIDER] },
    classifierEgress: { regions: classifierRegions, providers: classifierProviders },
    budgets: { hardCap: { currency: 'USD', amount: PILOT_HARD_CAP_USD } },
  };
  if (!validatorFor('policyRule')(rule)) {
    throw new Error(
      'pilot policy fails policyRule validation (check classifier endpoint metadata)',
    );
  }
  return rule as PolicyRule;
}

export interface CatalogSyncOptions {
  readonly publish: boolean;
  readonly approveReason?: string;
  readonly fetchImpl?: typeof fetch;
  readonly log?: (line: string) => void;
}

/** Fetch, map and report the shortlist; publish only when asked. Returns the exit code. */
export async function catalogSync(
  config: GatewayConfig,
  repoRoot: string,
  migrationsDir: string,
  options: CatalogSyncOptions,
): Promise<number> {
  const log = options.log ?? ((line: string) => console.log(line));
  const manifest = loadShortlist(repoRoot);
  const pool = createPool(config.databaseUrl, 2);
  try {
    if (config.autoMigrate) await migrateDatabase(pool, migrationsDir);
    const catalog = createCatalogStore(pool);
    const result = await ingestCatalog({
      catalogStore: catalog,
      include: manifest.models.map((model) => model.openRouterId),
      dryRun: true,
      sourceVersion: `openrouter+${manifest.version}@${new Date().toISOString()}`,
      ...(options.fetchImpl === undefined ? {} : { fetchImpl: options.fetchImpl }),
    });
    log(`shortlist ${manifest.version}: ${result.profiles.length} mapped`);
    for (const profile of result.profiles) {
      log(
        [
          `  ${profile.model.model}`,
          `in $${profile.prices.input.perMillionUnits}/M`,
          `out $${profile.prices.output.perMillionUnits}/M`,
          `tools ${profile.tools.genericToolCalling}`,
          `safe input ${profile.capacity.safeInputTokens}`,
        ].join(' | '),
      );
    }
    for (const missing of result.missing) log(`  MISSING from OpenRouter: ${missing}`);
    for (const rejected of result.rejected) log(`  REJECTED ${rejected.id}: ${rejected.reason}`);
    log(`diff ${result.diff}`);
    if (result.missing.length > 0 || result.rejected.length > 0) {
      log('not publishing: fix the shortlist or wait for the missing models');
      return 1;
    }
    if (!options.publish) {
      log('dry run: nothing written (pass --publish to activate)');
      return 0;
    }
    const createdAt = new Date().toISOString();
    const published = await publishStagedCatalog(catalog, result.profiles, {
      snapshotId: result.revision,
      allowFixture: false,
      createdAt,
      ...(options.approveReason === undefined
        ? {}
        : {
            approvals: result.profiles.map((profile) => ({
              revision: profile.revision,
              reason: options.approveReason as string,
            })),
          }),
    } as never);
    if (!published.ok) {
      log(`publish refused: ${published.error.message}`);
      return 1;
    }
    log(
      `published snapshot ${published.value.revision} with ${published.value.records.length} models`,
    );
    return 0;
  } finally {
    await pool.end().catch(() => undefined);
  }
}

/** Publish the pilot policies and issue one pilot API key (printed once by the caller). */
export async function bootstrapPilot(
  config: GatewayConfig,
  repoRoot: string,
  migrationsDir: string,
): Promise<string> {
  const manifest = loadShortlist(repoRoot);
  const rule = pilotPolicy(manifest, config);
  const pool = createPool(config.databaseUrl, 4);
  try {
    if (config.autoMigrate) await migrateDatabase(pool, migrationsDir);
    const access = createAccessStore(pool);
    const platform = await access.publishPolicy(
      PLATFORM_TENANT as TenantId,
      PILOT_PLATFORM_POLICY as never,
      rule,
      true,
    );
    if (!platform.ok) throw new Error(`platform policy: ${platform.error.message}`);
    const tenant = await access.publishPolicy(PILOT_TENANT, PILOT_POLICY as never, rule, true);
    if (!tenant.ok) throw new Error(`pilot policy: ${tenant.error.message}`);
    const issued = await access.issueApiKey(PILOT_TENANT, 'pilot', false);
    if (!issued.ok) throw new Error(`key issuance failed: ${issued.error.message}`);
    return issued.value.key;
  } finally {
    await pool.end().catch(() => undefined);
  }
}
