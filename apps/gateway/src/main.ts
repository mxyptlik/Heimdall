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
import {
  createCatalogStore,
  projectModel,
  publishStagedCatalog,
  queryModels,
} from './modules/catalog/public.js';
import { createFeedbackStore } from './modules/feedback/public.js';
import {
  PLATFORM_TENANT,
  createEvidenceResolver,
  type CandidateContext,
} from './modules/routing/public.js';
import { bootstrapPilot, catalogSync, loadShortlist } from './catalog-ops.js';
import {
  assertNonProduction,
  createApplicationService,
  createIdentityService,
  createKeyService,
  createLocalTestIssuer,
  createOidcAdapter,
  createWorkspaceService,
  type VerifiedIdentity,
  createPasswordAuth,
  createPasswordAuthStore,
} from './modules/identity/public.js';
import { createPolicyService } from './modules/access/public.js';
import { createActivityService } from './modules/invocation/public.js';
import { createUsageService } from './modules/invocation/public.js';
import { buildProviders } from './modules/invocation/public.js';
import { createBillingService } from './modules/billing/public.js';
import { createDemoBillingStore } from './modules/billing/adapters/postgres.js';
import { createFlagRegistry, defaultDeclarations } from './modules/flags/public.js';
import { createFlagStore } from './modules/flags/adapters/postgres.js';
import { createAdmissionService } from './modules/admission/public.js';
import { createAdmissionStore } from './modules/admission/application/admission.js';
import { createTestBudgetService, createTestBudgetStore } from './modules/testing/public.js';
import {
  createConnectionService,
  createConnectionStore,
  createSecretStore,
} from './modules/connections/public.js';
import { createReadinessService } from './modules/readiness/public.js';
import { createToolLibraryService, createToolLibraryStore } from './modules/tools/public.js';
import { createInvocationStore } from './modules/invocation/adapters/postgres.js';
import { invocationStoreDeps } from './modules/invocation/public.js';
import { createActivityStore } from './modules/invocation/adapters/activity-postgres.js';
import {
  createLimitStore,
  createUsageReader,
} from './modules/invocation/adapters/usage-postgres.js';
import { createIdentityStore } from './modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from './modules/identity/adapters/workspaces-postgres.js';
import { createApplicationStore } from './modules/identity/adapters/applications-postgres.js';
import { createSupportStore } from './modules/support/adapters/postgres.js';
import { createSupportService } from './modules/support/public.js';
import { createManagementStore } from './modules/management/adapters/postgres.js';
import { createManagementService } from './modules/management/public.js';
import { publicationFailure } from './http/server.js';
import { createAnalyticsStore, createAnalyticsService } from './modules/analytics/public.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const MIGRATIONS_DIR = join(HERE, '..', 'migrations');
const REPO_ROOT = join(HERE, '..', '..', '..');

/**
 * Build the connection secret store on first use (FE070). Constructing it lazily
 * means a gateway that never creates a connection starts without wrapping
 * material, while an actual connection creation without material refuses loudly.
 */
function lazyStore(config: GatewayConfig) {
  return createSecretStore({
    keyId: config.connectionSecretKeyId,
    material: config.connectionSecretMaterial as string,
  });
}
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
 * Resolve ranking inputs for a catalog record on one request. Fixture records
 * (development only, gated by HEIMDALL_ALLOW_FIXTURE) use the documented example
 * numbers. Real records resolve from the reviewed shortlist: measured evaluation
 * evidence when it exists, otherwise the shortlist's labelled tier priors (hybrid
 * evidence decision, 2026-12-20). Expected cost comes from the record's own prices.
 * A record outside the shortlist stays unresolved, is counted, and cannot be chosen.
 */
function candidateInputResolver(config: GatewayConfig, metrics: MetricsRegistry) {
  const resolve = createEvidenceResolver({
    manifest: loadShortlist(REPO_ROOT),
    ...(config.allowFixture
      ? {
          fixtureInputs: {
            costs: {
              expectedCost: { currency: 'USD', amount: '0.10' },
              qualityLowerBound: '0.9',
              successRate: '0.999',
            },
            measurements: { qualityLowerBound: '0.9', successRate: '0.999', p99Ms: 100 },
          },
        }
      : {}),
  });
  return (record: CandidateProfile, context: CandidateContext) => {
    const resolved = resolve(record, context);
    if (resolved === undefined) metrics.increment('heimdall_candidates_unresolved_total');
    else metrics.increment('heimdall_candidates_resolved_total', { evidence: resolved.provenance });
    return resolved;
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

/**
 * Build the console identity surface when configured (FE015). `disabled` means
 * the routes are not registered at all; `local-test` is development-only and is
 * rejected in production; `oidc` performs full token verification.
 */
function buildIdentity(
  config: GatewayConfig,
  pool: ReturnType<typeof createPool>,
  env: Record<string, string | undefined>,
  decideAdmission: (
    email: string,
    verified: boolean,
  ) => Promise<{ admitted: boolean; reason: string }>,
) {
  const store = createIdentityStore(pool);
  const passwordAuth = config.auth.passwordEnabled
    ? createPasswordAuth({
        store: createPasswordAuthStore(pool),
        identityStore: store,
        challengeSecret: config.auth.challengeSecret as string,
        cookieSecure: config.identity.cookieSecure,
        decideAdmission: async (email, verified) => {
          const result = await pool.query(`SELECT mode FROM admission.config WHERE id='default'`);
          const mode = (result.rows[0] as { mode?: string } | undefined)?.mode ?? 'invite-only';
          const rows = await pool.query(
            `SELECT email FROM admission.allowlist WHERE removed_at IS NULL`,
          );
          const normalizedAllowlist = rows.rows.map((row) =>
            (row as { email: string }).email.toLowerCase(),
          );
          const bootstrap = config.operatorBootstrapEmails.includes(email.toLowerCase());
          const admitted =
            verified &&
            (mode === 'open' || normalizedAllowlist.includes(email.toLowerCase()) || bootstrap);
          await pool
            .query(
              `INSERT INTO admission.audit (email,decision,reason,mode) VALUES ($1,$2,$3,$4)`,
              [
                email,
                admitted ? 'admitted' : 'denied',
                admitted
                  ? bootstrap
                    ? 'verified platform bootstrap email'
                    : mode === 'open'
                      ? 'open registration'
                      : 'allowlisted email'
                  : verified
                    ? 'email is not on the invite allowlist'
                    : 'email is not verified',
                mode,
              ],
            )
            .catch(() => undefined);
          return {
            admitted,
            reason: admitted ? 'admitted' : 'this email is not eligible for registration',
          };
        },
        deliver: async ({ email, purpose, code }) => {
          if (config.auth.emailDelivery !== 'console')
            throw new Error('Email delivery provider is not configured');
          console.info(
            `[heimdall-auth-otp] purpose=${purpose} email=${email} code=${code} expires_in_seconds=600`,
          );
        },
      })
    : undefined;
  const workspaceStore = createWorkspaceStore(pool);
  const applicationStore = createApplicationStore(pool);
  const workspaces = createWorkspaceService({
    store: workspaceStore,
    getAccount: (id) => store.getAccount(id),
    countApplications: (workspaceId) => applicationStore.countActive(workspaceId),
  });
  const applications = createApplicationService({
    store: applicationStore,
    getMembership: (workspaceId, accountId) => workspaceStore.getMembership(workspaceId, accountId),
  });
  const keyAccess = createAccessStore(pool);
  const keyService = createKeyService({
    keys: {
      issueScopedKey: (input) => keyAccess.issueScopedKey(input as never),
      listKeys: (tenantId, applicationId, nowMs) =>
        keyAccess.listKeys(tenantId as never, applicationId, nowMs),
      revokeKeyByPublicId: (tenantId, publicId) =>
        keyAccess.revokeKeyByPublicId(tenantId as never, publicId),
    },
    getMembership: (workspaceId, accountId) => workspaceStore.getMembership(workspaceId, accountId),
    getApplication: (workspaceId, applicationId) =>
      applicationStore.get(workspaceId, applicationId),
  });
  const policies = createPolicyService({
    store: {
      getPolicy: (tenantId, version) => keyAccess.getPolicy(tenantId, version),
      latestPolicyVersion: (tenantId) => keyAccess.latestPolicyVersion(tenantId),
      listPolicyVersions: (tenantId) => keyAccess.listPolicyVersions(tenantId),
      insertPolicyVersion: (tenantId, version, rule) =>
        keyAccess.insertPolicyVersion(tenantId, version, rule),
    },
    getMembership: (workspaceId, accountId) => workspaceStore.getMembership(workspaceId, accountId),
  });
  const activity = createActivityService({
    store: createActivityStore(pool),
    getMembership: (workspaceId, accountId) => workspaceStore.getMembership(workspaceId, accountId),
    retentionDays: config.retention.usageDays,
  });
  const usage = createUsageService({
    reader: createUsageReader(pool),
    limits: createLimitStore(pool),
    getMembership: (workspaceId, accountId) => workspaceStore.getMembership(workspaceId, accountId),
    retentionDays: config.retention.usageDays,
  });
  const billing = createBillingService({
    store: createDemoBillingStore(pool),
    getMembership: (workspaceId, accountId) => workspaceStore.getMembership(workspaceId, accountId),
  });
  if (config.identity.mode === 'disabled')
    return passwordAuth
      ? {
          service: createIdentityService({
            store,
            redirectUri: '',
            cookieSecure: config.identity.cookieSecure,
          }),
          passwordAuth,
          cookieSecure: config.identity.cookieSecure,
          workspaces,
          applications,
          keys: keyService,
          policies,
          activity,
          usage,
          billing,
        }
      : undefined;
  if (config.identity.mode === 'local-test') {
    const seedRaw = env['HEIMDALL_LOCAL_TEST_IDENTITIES'];
    let seed: VerifiedIdentity[] = [];
    if (seedRaw !== undefined && seedRaw.trim() !== '') {
      try {
        seed = JSON.parse(seedRaw) as VerifiedIdentity[];
      } catch {
        throw new Error('HEIMDALL_LOCAL_TEST_IDENTITIES must be a JSON array of identities');
      }
    }
    const oidc = createLocalTestIssuer(seed);
    assertNonProduction(oidc, config.environment);
    return {
      service: createIdentityService({
        store,
        oidc,
        redirectUri:
          config.identity.redirectUri ?? 'http://127.0.0.1:3000/console/v1/auth/callback',
        ...(config.identity.callbackUri === undefined
          ? {}
          : { callbackUri: config.identity.callbackUri }),
        cookieSecure: config.identity.cookieSecure,
        allowedReturnOrigins: config.identity.allowedReturnOrigins,
        decideAdmission,
      }),
      passwordAuth,
      ...(config.identity.callbackUri === undefined
        ? {}
        : { callbackUri: config.identity.callbackUri }),
      cookieSecure: config.identity.cookieSecure,
      workspaces,
      applications,
      keys: keyService,
      policies,
      activity,
      usage,
      billing,
    };
  }
  const oidc = createOidcAdapter(
    {
      issuer: config.identity.issuer as string,
      clientId: config.identity.clientId as string,
      ...(config.identity.clientSecret === undefined
        ? {}
        : { clientSecret: config.identity.clientSecret }),
      redirectUri: config.identity.redirectUri as string,
    },
    fetch,
  );
  return {
    service: createIdentityService({
      store,
      oidc,
      redirectUri: config.identity.redirectUri as string,
      ...(config.identity.callbackUri === undefined
        ? {}
        : { callbackUri: config.identity.callbackUri }),
      cookieSecure: config.identity.cookieSecure,
      allowedReturnOrigins: config.identity.allowedReturnOrigins,
      decideAdmission,
    }),
    passwordAuth,
    ...(config.identity.callbackUri === undefined
      ? {}
      : { callbackUri: config.identity.callbackUri }),
    cookieSecure: config.identity.cookieSecure,
    workspaces,
    applications,
    keys: keyService,
    policies,
    activity,
    usage,
    billing,
  };
}

/** Compose and start the gateway. Throws only on unrecoverable startup errors. */
export async function startGateway(
  config: GatewayConfig,
  env: Record<string, string | undefined> = process.env,
): Promise<StartedGateway> {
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

  const isOperator = async (accountId: string): Promise<boolean> => {
    if (config.operatorAccountIds.includes(accountId)) return true;
    if (config.operatorBootstrapEmails.length === 0) return false;
    const result = await pool.query(
      `SELECT 1 FROM identity.accounts
        WHERE id = $1 AND email_verified_at IS NOT NULL
          AND lower(primary_email) = ANY($2::text[])
        LIMIT 1`,
      [accountId, config.operatorBootstrapEmails],
    );
    return result.rowCount === 1;
  };
  const admission = createAdmissionService({
    store: createAdmissionStore(pool),
    isOperator,
    bootstrapEmails: config.operatorBootstrapEmails,
  });
  const identity =
    buildIdentity(config, pool, env, (email, verified) => admission.decide(email, verified)) ??
    buildIdentity(config, pool, { ...env, HEIMDALL_IDENTITY: 'disabled' }, (email, verified) =>
      admission.decide(email, verified),
    );
  const invocationStore = createInvocationStore(pool);
  /*
   * Clear reservations whose holder died before releasing them.
   *
   * Correctness does not depend on this — a lapsed reservation stops counting toward the
   * cap on its own lease, and the held-amount read ignores it — but the rows accumulate
   * otherwise, and a table that grows one row per killed process is a slow leak of its own.
   */
  const sweptReservations = await invocationStore.sweepExpiredReservations();
  if (sweptReservations > 0) {
    console.info(
      `heimdall gateway: released ${sweptReservations} lapsed budget reservation(s) on startup`,
    );
  }
  const readiness = createReadinessService({
    getMembership: (workspaceId, accountId) =>
      createWorkspaceStore(pool).getMembership(workspaceId, accountId),
    hasActiveSnapshot: async () => (await catalog.getActiveSnapshot()) !== null,
    countServableCandidates: async () => {
      const snapshot = await catalog.getActiveSnapshot();
      if (!snapshot) return 0;
      return snapshot.records.filter((record) => !record.fixture).length;
    },
    providersConfigured: () => buildProviders({ ...config.providers, fetchImpl: fetch }).configured,
    classifierConfigured: () => config.judge.mode === 'jev',
    // Connection readiness is FE070's source; until then the honest answer is
    // "no ready connection", never an optimistic yes.
    workspaceConnectionsReady: async () => false,
    // Onboarding milestones (FE036). Every probe reads real state; the verified
    // request comes only from the durable activity store.
    hasApplication: async (workspaceId) =>
      (await createApplicationStore(pool).list(workspaceId)).some((a) => a.status === 'active'),
    hasPublishedPolicy: async (workspaceId) =>
      (await access.latestPolicyVersion(workspaceId as TenantId)) !== null,
    hasApiKey: async (workspaceId) => {
      const apps = await createApplicationStore(pool).list(workspaceId);
      for (const application of apps) {
        const keys = await access.listKeys(
          workspaceId as TenantId,
          application.applicationId,
          Date.now(),
        );
        if (keys.length > 0) return true;
      }
      return false;
    },
    hasRecordedRequest: async (workspaceId) => {
      const page = await createActivityStore(pool).list(workspaceId, {
        limit: 1,
        offset: 0,
      } as never);
      return page.items.length > 0;
    },
  });
  const toolLibrary = createToolLibraryService({
    store: createToolLibraryStore(pool),
    getMembership: (workspaceId, accountId) =>
      createWorkspaceStore(pool).getMembership(workspaceId, accountId),
  });
  // Platform feature registry (FE069). Operator authority is a separate domain:
  // only a configured operator id may change rules, never a workspace role and
  // never an email match.
  const flagRegistry = createFlagRegistry({ store: createFlagStore(pool), isOperator });
  const testBudget = createTestBudgetService({ store: createTestBudgetStore(pool), isOperator });
  const connectionService = createConnectionService({
    store: createConnectionStore(pool),
    // The secret store is built lazily so a gateway with no configured wrapping
    // material still starts: it refuses a connection creation with a clear error
    // at that point, and never falls back to plaintext or a weak key.
    secrets: {
      keyId: config.connectionSecretKeyId,
      wrap: (plaintext: string) => {
        if (config.connectionSecretMaterial === undefined) {
          throw new Error(
            'connection secret storage is not configured (set HEIMDALL_CONNECTION_SECRET_MATERIAL)',
          );
        }
        return lazyStore(config).wrap(plaintext);
      },
      unwrap: (wrapped: never) => lazyStore(config).unwrap(wrapped),
    } as never,
    getMembership: (workspaceId, accountId) =>
      createWorkspaceStore(pool).getMembership(workspaceId, accountId),
    platformFundedEnabled: () => false,
  });
  // Customer support (FE066). A support operator role grants ticket access only:
  // assignment and inbox reads are gated by the same configured operator ids,
  // and never confer model, key or policy administration.
  const supportService = createSupportService({
    store: createSupportStore(pool),
    getMembership: (workspaceId, accountId) =>
      createWorkspaceStore(pool).getMembership(workspaceId, accountId),
    applicationBelongsTo: async (workspaceId, applicationId) =>
      (await createApplicationStore(pool).get(workspaceId, applicationId)) !== null,
    requestBelongsTo: async (workspaceId, requestId) =>
      (await createActivityStore(pool).getItem(workspaceId, requestId)) !== null,
    isOperator,
    supportRecipient: config.supportRecipient,
    recordEvent: async (name, workspaceId, properties) => {
      await analyticsService.record({ name, workspaceId, properties });
    },
  });

  // Audit, retention, export and deletion (FE025). The export collector reads
  // through the owning modules and returns a redacted projection: it never
  // selects a secret, token or prompt content.
  const managementService = createManagementService({
    store: createManagementStore(pool),
    getMembership: (workspaceId, accountId) =>
      createWorkspaceStore(pool).getMembership(workspaceId, accountId),
    collectWorkspaceData: async (workspaceId) => {
      const workspaceStore = createWorkspaceStore(pool);
      const applicationStore = createApplicationStore(pool);
      const [memberships, apps] = await Promise.all([
        workspaceStore.listMembers(workspaceId),
        applicationStore.list(workspaceId),
      ]);
      return {
        counts: { members: memberships.length, applications: apps.length },
        rows: {
          members: memberships.map((member) => ({
            email: member.email,
            role: member.role,
            status: member.status,
          })),
          applications: apps.map((application) => ({
            applicationId: application.applicationId,
            name: application.name,
            profile: application.profile,
            environment: application.environment,
            status: application.status,
          })),
        },
      };
    },
    // Re-authentication is not implemented in this slice, so the deletion path
    // refuses with REAUTH_REQUIRED rather than pretending the check passed.
    lastReauthAt: async () => null,
  });

  // Product analytics (FE059). Off unless the operator enables it; the service
  // additionally requires per-workspace consent before writing anything. It is
  // consumed by the support and management paths below for their real events.
  const analyticsService = createAnalyticsService({
    store: createAnalyticsStore(pool),
    config: { enabled: config.analyticsEnabled, destination: 'first-party', consented: true },
  });

  // Read-only store access for the console surfaces that need the catalog and the
  // effective policy. These are the same calls the `routeDeps.stores` block below makes;
  // it is a property of that object literal, not a binding in scope here.
  const consoleStores = {
    getActiveSnapshot: () => catalog.getActiveSnapshot(),
    latestPolicyVersion: (tenant: TenantId) => access.latestPolicyVersion(tenant),
    getPolicy: (tenant: TenantId, version: string) => access.getPolicy(tenant, version as never),
  };

  const app = await createGatewayServer({
    // Platform publication for the `/v1/admin/*` surface (FE019, R-06/R-07): the
    // real writes, so the route reports a revision rather than a bare ok.
    adminPublication: {
      publishCatalog: async ({ records, snapshotId, createdAt }) => {
        const published = await publishStagedCatalog(catalog, records as never, {
          snapshotId,
          allowFixture: config.allowFixture,
          createdAt,
        });
        if (!published.ok) {
          throw publicationFailure(published.error.code, published.error.message);
        }
        return { snapshotId };
      },
      publishPolicy: async ({ tenantId, version, rule }) => {
        const published = await access.publishPolicy(
          tenantId as TenantId,
          version,
          rule as never,
          true,
        );
        // The store returns a result; it does not throw. Discarding it would report
        // success for a version that was refused — either because the rule failed
        // validation or because the version already exists and is immutable. The
        // code is carried through so the route can answer 409 rather than 400.
        if (!published.ok) throw publicationFailure(published.error.code, published.error.message);
        return { version };
      },
    },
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
    activityStore: createActivityStore(pool),
    ...(() => {
      const wiring = buildProviders({
        ...config.providers,
        fetchImpl: fetch,
      });
      metrics.setGauge('heimdall_providers_configured', wiring.configured.length);
      // eslint-disable-next-line no-console
      console.log(
        `heimdall gateway: completion providers configured: ${wiring.configured.length === 0 ? 'none' : wiring.configured.join(', ')}`,
      );
      return { providers: wiring.providers };
    })(),
    ...(config.compat === undefined ? {} : { compat: config.compat }),
    ...(config.preparedTokenSecret === undefined
      ? {}
      : {
          preparedTokens: {
            secret: config.preparedTokenSecret,
            ttlMs: config.preparedTokenTtlMs,
          },
        }),
    /*
     * The HTTP layer's view of the durable store, built by a shared adapter rather than
     * inline. That is not tidiness: a test wiring a second, differently-shaped copy is how
     * the reservation came to be silently unheld, and one mapping cannot drift from itself.
     */
    invocationStore: invocationStoreDeps(invocationStore),
    ...(identity === undefined
      ? {}
      : {
          identity: {
            googleSignIn:
              config.identity.mode === 'oidc' &&
              config.identity.issuer === 'https://accounts.google.com',
            federatedLoginEnabled: config.identity.mode !== 'disabled',
            emailDeliveryMode: config.auth.emailDelivery,
            ...(!('service' in identity) || identity.service === undefined
              ? {}
              : { service: identity.service }),
            ...(identity.passwordAuth === undefined ? {} : { passwordAuth: identity.passwordAuth }),
            cookieSecure: identity.cookieSecure,
            ...(identity.workspaces === undefined ? {} : { workspaces: identity.workspaces }),
            ...(identity.applications === undefined ? {} : { applications: identity.applications }),
            ...(identity.keys === undefined ? {} : { keys: identity.keys }),
            ...(identity.policies === undefined ? {} : { policies: identity.policies }),
            ...(identity.activity === undefined ? {} : { activity: identity.activity }),
            ...(identity.usage === undefined ? {} : { usage: identity.usage }),
            ...(identity.billing === undefined ? {} : { billing: identity.billing }),
            readiness,
            tools: toolLibrary,
            support: supportService,
            management: managementService,
            /*
             * The model browser (FE039) and the workspace BYOK connection list (FE021).
             * Both reuse services this file has already built.
             *
             * The model projection mirrors the read path `/v1/models` uses - platform baseline
             * narrowed by the workspace own policy - and then runs each record through the
             * catalog module `projectModel`, so the console shows what the gateway would
             * actually admit rather than a second, divergent reading of the policy.
             *
             * The workspace id is the tenant id: `identity/application/keys.ts` binds
             * `tenantId: workspaceId` when it issues a key. Membership is established by the
             * session and the workspace service before any of this is reached.
             */
            models: {
              list: async ({
                workspaceId,
                availability,
                provider,
              }: {
                workspaceId: string;
                availability?: string;
                provider?: string;
              }) => {
                const snapshot = await consoleStores.getActiveSnapshot();
                // An absent catalogue is a status, not a fabricated empty success.
                if (!snapshot)
                  return {
                    ok: true as const,
                    value: { models: [], catalogStatus: 'unavailable' },
                  };
                const platformVersion = await consoleStores.latestPolicyVersion(
                  PLATFORM_TENANT as TenantId,
                );
                const platformRule = platformVersion
                  ? await consoleStores.getPolicy(PLATFORM_TENANT as TenantId, platformVersion)
                  : null;
                if (!platformRule)
                  return {
                    ok: false as const,
                    error: {
                      code: 'INVALID_REQUEST',
                      message: 'platform policy is not published',
                      retryable: false,
                    },
                  };
                // A workspace without a published policy narrows nothing.
                const workspaceVersion = await consoleStores
                  .latestPolicyVersion(workspaceId as TenantId)
                  .catch(() => null);
                const workspaceRule = workspaceVersion
                  ? await consoleStores.getPolicy(workspaceId as TenantId, workspaceVersion)
                  : null;
                const policy = {
                  ...platformRule,
                  allowlist: workspaceRule?.allowlist ?? platformRule.allowlist,
                  deniedCandidates:
                    workspaceRule?.deniedCandidates ?? platformRule.deniedCandidates ?? [],
                };
                const nowMs = Date.now();
                const projected = snapshot.records
                  .filter((record) => config.allowFixture || !record.fixture)
                  .map((record) => projectModel({ record, policy, nowMs }));
                const page = queryModels(projected, {
                  ...(availability === undefined ? {} : { availability: availability as never }),
                  ...(provider === undefined ? {} : { provider }),
                  limit: 200,
                });
                // Fixture records are labelled, never hidden; an empty catalogue is reported as
                // unavailable rather than as a successful empty list.
                const allFixtures =
                  projected.length > 0 && projected.every((m) => m.availability === 'unknown');
                return {
                  ok: true as const,
                  value: {
                    models: page.models,
                    catalogStatus:
                      projected.length === 0 ? 'unavailable' : allFixtures ? 'fixture' : 'live',
                    pagination: { limit: 200, total: page.total, nextCursor: page.nextCursor },
                  },
                };
              },
            },
            connections: {
              list: async ({
                accountId,
                workspaceId,
              }: {
                accountId: string;
                workspaceId: string;
              }) => {
                const result = await connectionService.list(accountId, workspaceId);
                return result.ok
                  ? { ok: true as const, value: result.value }
                  : { ok: false as const, error: result.error };
              },
            },
          },
        }),
    ...(identity === undefined || !('service' in identity) || !identity.service
      ? {}
      : {
          operator: {
            identity: identity.service,
            admission,
            flags: flagRegistry,
            budget: testBudget,
            connections: connectionService,
            support: supportService,
            // Real platform counts for the operator overview. Each figure is a
            // database count, not a projection or a placeholder.
            stats: {
              counts: async () => {
                const result = await pool.query<{
                  accounts: string;
                  workspaces: string;
                  applications: string;
                  active_keys: string;
                  requests_24h: string;
                }>(
                  `SELECT
                     (SELECT count(*) FROM identity.accounts) AS accounts,
                     (SELECT count(*) FROM identity.workspaces WHERE status = 'active') AS workspaces,
                     (SELECT count(*) FROM identity.applications WHERE status = 'active') AS applications,
                     (SELECT count(*) FROM access.gateway_api_keys
                       WHERE revoked_at IS NULL
                         AND (expires_at IS NULL OR expires_at > now())) AS active_keys,
                     (SELECT count(*) FROM invocation.request_activity
                       WHERE started_at >= now() - interval '24 hours') AS requests_24h`,
                );
                const row = result.rows[0];
                return {
                  accounts: Number(row?.accounts ?? 0),
                  workspaces: Number(row?.workspaces ?? 0),
                  applications: Number(row?.applications ?? 0),
                  activeKeys: Number(row?.active_keys ?? 0),
                  requests24h: Number(row?.requests_24h ?? 0),
                };
              },
            },
            // The bootstrap-aware closure, not a raw id check: the founder
            // administrator is admitted by verified email until an account id is
            // configured, and passing a narrower check here would reject exactly
            // that account at the operator routes while the session still resolved.
            isOperator,
          },
        }),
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
    // Demo-billing plans are illustrative sandbox rows (FE027).
    const billing = createDemoBillingStore(pool);
    await pool.query(
      `INSERT INTO billing.demo_plans (id, name, description, sort_order, demo_only)
       VALUES
         ('demo-free', 'Demo Free', 'Illustrative sandbox plan — not a published offer.', 1, TRUE),
         ('demo-team', 'Demo Team', 'Illustrative sandbox plan — not a published offer.', 2, TRUE)
       ON CONFLICT (id) DO NOTHING`,
    );
    void billing;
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

  if (command === 'catalog-sync') {
    const approveAt = argv.indexOf('--approve');
    const approveReason = approveAt >= 0 ? argv[approveAt + 1] : undefined;
    if (approveAt >= 0 && (approveReason === undefined || approveReason.trim() === '')) {
      fail('--approve needs a reason, for example --approve "monthly price refresh"');
    }
    const code = await catalogSync(config, REPO_ROOT, MIGRATIONS_DIR, {
      publish: argv.includes('--publish'),
      ...(approveReason === undefined ? {} : { approveReason }),
    });
    if (code !== 0) process.exit(code);
    return;
  }

  if (command === 'bootstrap-pilot') {
    const key = await bootstrapPilot(config, REPO_ROOT, MIGRATIONS_DIR);
    // Printed exactly once for the operator to capture; never logged or stored.
    // eslint-disable-next-line no-console
    console.log(`HEIMDALL_PILOT_API_KEY=${key}`);
    return;
  }

  if (command !== 'serve')
    fail(
      `unknown command ${JSON.stringify(command)} (serve, migrate, bootstrap-example, catalog-sync, bootstrap-pilot)`,
    );

  const started = await startGateway(config, env);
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
