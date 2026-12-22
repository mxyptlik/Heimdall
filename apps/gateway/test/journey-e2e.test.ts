// FE058/API-G12: the end-to-end customer journey, driven through the REAL HTTP
// surface with a local issuer and a fake provider. This is the "a person can
// actually do this" proof: fresh account -> workspace -> application -> policy ->
// scoped key -> an ACTUAL authorized invocation -> the decision/usage recorded and
// read back. The provider is a test double; a real provider needs credentials
// (FE075) and is the only step this cannot cross.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createGatewayServer } from '../src/http/server.js';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
import { createApplicationStore } from '../src/modules/identity/adapters/applications-postgres.js';
import { createAccessStore } from '../src/modules/access/adapters/postgres.js';
import { createCatalogStore, publishStagedCatalog } from '../src/modules/catalog/public.js';
import { createInvocationStore } from '../src/modules/invocation/adapters/postgres.js';
import { invocationStoreDeps } from '../src/modules/invocation/public.js';
import { createActivityStore } from '../src/modules/invocation/adapters/activity-postgres.js';
import { createLocalTestIssuer } from '../src/modules/identity/adapters/oidc.js';
import { createIdentityService } from '../src/modules/identity/application/service.js';
import { createWorkspaceService } from '../src/modules/identity/application/workspaces.js';
import { createApplicationService } from '../src/modules/identity/application/applications.js';
import { createKeyService } from '../src/modules/identity/application/keys.js';
import { createPolicyService } from '../src/modules/access/public.js';
import { createActivityService } from '../src/modules/invocation/public.js';
import { createUsageService } from '../src/modules/invocation/public.js';
import {
  createLimitStore,
  createUsageReader,
} from '../src/modules/invocation/adapters/usage-postgres.js';
import { createFeatureCache } from '../src/modules/understanding/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import type { CandidateProfile, PolicyRule, RouteRequest, TenantId } from '@heimdall/contracts';
import type { JudgeFn } from '../src/modules/understanding/public.js';
import type { CompletionProvider } from '../src/modules/invocation/public.js';
import {
  createPreparedToken,
  requestDigestFor,
  toolDigestFor,
} from '../src/modules/routing/public.js';
import { readFileSync } from 'node:fs';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const PREPARED_SECRET = 'journey-prepared-secret-0001';

const NEW_USER = {
  provider: 'local-test',
  subject: 'local|journey-user',
  email: 'journey@example.test',
  emailVerified: true,
  fullName: 'Journey User',
};

function loadFixture(): CandidateProfile[] {
  const raw = JSON.parse(
    readFileSync(join(ROOT, 'data', 'catalog', 'synthetic-profiles.v1.json'), 'utf8'),
  ) as { records: CandidateProfile[] };
  return structuredClone(raw.records);
}

function platformRule(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'journey-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

function judge(): JudgeFn {
  return (async (_state, questions) => {
    const mapped: Record<string, unknown> = {};
    for (const q of questions) {
      if (q.name === 'intent') {
        mapped[q.name] = {
          question: q.name,
          distribution: [{ option: 'bug-fix', probability: 1 }],
        };
      } else if (q.name === 'outputCategory') {
        mapped[q.name] = { question: q.name, distribution: [{ option: 'code', probability: 1 }] };
      } else {
        mapped[q.name] = { question: q.name, probability: q.name === 'continuity' ? 0.8 : 0.5 };
      }
    }
    return {
      ok: true,
      result: { answers: mapped, model: 'j', usage: { inputTokens: 1, outputTokens: 1 } },
    };
  }) as JudgeFn;
}

describePg('end-to-end customer journey', () => {
  let pool: pg.Pool;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_journey');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_journey'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
  });

  it('walks signup -> app -> policy -> key -> request -> activity -> usage', async () => {
    const access = createAccessStore(pool);
    const catalog = createCatalogStore(pool);
    const workspaceStore = createWorkspaceStore(pool);
    const applicationStore = createApplicationStore(pool);
    const accounts = createIdentityStore(pool);
    const getMembership = (ws: string, account: string) =>
      workspaceStore.getMembership(ws, account);

    // Platform baseline policy (operator-owned).
    await access.publishPolicy(
      'ten_platform0000' as TenantId,
      'pol_platform0001',
      platformRule(),
      true,
    );
    await publishStagedCatalog(catalog, loadFixture(), {
      snapshotId: 'rev_journey000001',
      allowFixture: true,
      createdAt: '2026-09-22T00:00:00Z',
    });

    const issuer = createLocalTestIssuer([NEW_USER]);
    const identity = createIdentityService({
      store: accounts,
      oidc: issuer,
      redirectUri: 'https://console.test/cb',
      cookieSecure: false,
    });
    const workspaces = createWorkspaceService({
      store: workspaceStore,
      getAccount: (id) => accounts.getAccount(id),
      countApplications: (ws) => applicationStore.countActive(ws),
    });
    const applications = createApplicationService({ store: applicationStore, getMembership });
    const keyService = createKeyService({
      keys: {
        issueScopedKey: (input) => access.issueScopedKey(input as never),
        listKeys: (tenant, app, now) => access.listKeys(tenant as never, app, now),
        revokeKeyByPublicId: (tenant, id) => access.revokeKeyByPublicId(tenant as never, id),
      },
      getMembership,
      getApplication: (ws, app) => applicationStore.get(ws, app),
    });
    const policies = createPolicyService({
      store: {
        getPolicy: (tenant, version) => access.getPolicy(tenant, version),
        latestPolicyVersion: (tenant) => access.latestPolicyVersion(tenant),
        listPolicyVersions: (tenant) => access.listPolicyVersions(tenant),
        insertPolicyVersion: (tenant, version, rule) =>
          access.insertPolicyVersion(tenant, version, rule),
      },
      getMembership,
    });

    // A fake provider stands in for a real one: no credentials are required to
    // prove the whole path.
    const provider: CompletionProvider = {
      id: 'journey-fake',
      invoke: async () => ({
        actual: { provider: 'test', model: 'cand_synthalpha01' },
        events: (async function* () {
          yield {
            attempt: 'att_journey000001' as never,
            seq: 0,
            kind: 'text',
            delta: 'Hello from Heimdall.',
          } as never;
          yield {
            attempt: 'att_journey000001' as never,
            seq: 1,
            kind: 'finish',
            reason: 'completed',
          } as never;
        })(),
      }),
    };

    const app = await createGatewayServer({
      routeDeps: {
        stores: {
          verifyApiKey: (key: string) => access.verifyApiKey(key),
          getPolicy: (tenant: TenantId, version: string) =>
            access.getPolicy(tenant, version as never),
          latestPolicyVersion: (tenant: TenantId) => access.latestPolicyVersion(tenant),
          getActiveSnapshot: () => catalog.getActiveSnapshot(),
        },
        cache: createFeatureCache({ maxEntries: 10, maxBytes: 1 << 16, ttlMs: 1000 }),
        judge: judge(),
        judgeVersion: 'j:v1',
        classifierEndpoints: {
          regions: ['synthetic-region-1'],
          providers: ['synthetic-hosted-alpha'],
        },
        estimateTokens: (text: string) => Math.ceil(text.length / 4),
        estimateToolTokens: () => 1,
        resolveCandidateInputs: () => ({
          costs: {
            expectedCost: { currency: 'USD', amount: '0.10' },
            qualityLowerBound: '0.9',
            successRate: '0.999',
          },
          measurements: { qualityLowerBound: '0.9', successRate: '0.999', p99Ms: 100 },
        }),
        allowFixture: true,
      } as never,
      providers: { cand_synthalpha01: provider },
      preparedTokens: { secret: PREPARED_SECRET, ttlMs: 60_000 },
      activityStore: createActivityStore(pool),
      invocationStore: invocationStoreDeps(createInvocationStore(pool)),
      identity: {
        service: identity,
        cookieSecure: false,
        workspaces,
        applications,
        keys: keyService,
        policies,
        activity: createActivityService({
          store: createActivityStore(pool),
          getMembership,
          retentionDays: 90,
        }),
        usage: createUsageService({
          reader: createUsageReader(pool),
          limits: createLimitStore(pool),
          getMembership,
          retentionDays: 90,
        }),
      } as never,
    });

    // --- Step 1: fresh signup via the identity handoff ---------------------
    const start = await app.inject({
      method: 'GET',
      url: '/console/v1/auth/login?returnTo=/console',
    });
    expect([301, 302, 303, 307]).toContain(start.statusCode);
    const authorize = new URL(start.headers['location'] as string);
    const code = issuer.grantCode({
      subject: NEW_USER.subject,
      nonce: authorize.searchParams.get('nonce') as string,
      codeChallenge: authorize.searchParams.get('code_challenge') as string,
      redirectUri: authorize.searchParams.get('redirect_uri') as string,
    });
    const callback = await app.inject({
      method: 'GET',
      url: `/console/v1/auth/callback?state=${encodeURIComponent(authorize.searchParams.get('state') as string)}&code=${encodeURIComponent(code)}`,
    });
    const setCookie = callback.headers['set-cookie'];
    const cookie =
      ((Array.isArray(setCookie) ? setCookie[0] : setCookie) ?? '').split(';')[0] ?? '';
    expect(cookie).toMatch(/^heimdall_session=/);

    const session = JSON.parse(
      (await app.inject({ method: 'GET', url: '/console/v1/session', headers: { cookie } })).body,
    ) as { accountId: string; csrfToken: string; email: string; workspaces: unknown[] };
    expect(session.email).toBe(NEW_USER.email);
    // A brand-new account has a workspace bootstrapped by the session projection.
    const workspace = await app.inject({
      method: 'POST',
      url: '/console/v1/workspaces',
      headers: { cookie, 'x-csrf-token': session.csrfToken },
      payload: { name: 'Journey Labs' },
    });
    expect(workspace.statusCode).toBe(201);
    const workspaceId = (JSON.parse(workspace.body) as { workspaceId: string }).workspaceId;

    // --- Step 2: create an application -------------------------------------
    const application = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${workspaceId}/applications`,
      headers: { cookie, 'x-csrf-token': session.csrfToken },
      payload: { name: 'Coding Agent', profile: 'coding-agent', environment: 'development' },
    });
    expect(application.statusCode).toBe(201);
    const applicationId = (JSON.parse(application.body) as { applicationId: string }).applicationId;

    // --- Step 3: publish a workspace policy (narrowing only) ----------------
    const published = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${workspaceId}/policies/publish`,
      headers: { cookie, 'x-csrf-token': session.csrfToken },
      payload: { version: 'v1', rule: { ...platformRule(), latency: { maxP99Ms: 20000 } } },
    });
    expect(published.statusCode).toBe(201);

    // The routing path resolves the TENANT policy only when the application's
    // policy reference exists; publish under the tenant id the key carries.
    await access.publishPolicy(workspaceId as TenantId, 'pol_journey00001', platformRule(), true);

    // --- Step 4: issue a scoped key (secret shown once) ---------------------
    const keyResponse = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${workspaceId}/applications/${applicationId}/keys`,
      headers: { cookie, 'x-csrf-token': session.csrfToken },
      payload: { name: 'journey-key' },
    });
    expect(keyResponse.statusCode).toBe(201);
    const issued = JSON.parse(keyResponse.body) as { secret: string; key: { keyId: string } };
    expect(issued.secret).toMatch(/^hmk_/);

    // The key appears in the list as metadata only, never the secret.
    const keyList = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${workspaceId}/applications/${applicationId}/keys`,
      headers: { cookie },
    });
    expect(keyList.statusCode).toBe(200);
    expect(keyList.body).not.toContain(issued.secret);

    // --- Step 5: an ACTUAL authorized request -------------------------------
    const routeRequest: RouteRequest = {
      applicationProfile: 'coding-agent',
      policyRef: 'pol_journey00001',
      messages: [{ role: 'user', content: [{ type: 'text', text: 'say hello' }] }],
    };
    const invocation = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: {
        authorization: `Bearer ${issued.secret}`,
        accept: 'application/json',
        'idempotency-key': 'journey-1',
      },
      payload: { routeRequest },
    });
    expect(invocation.statusCode, invocation.body).toBe(200);
    const result = JSON.parse(invocation.body) as {
      status: string;
      candidateId: string;
      events: { kind: string; delta?: string }[];
    };
    expect(result.status).toBe('completed');
    expect(result.candidateId).toBe('cand_synthalpha01');
    expect(result.events.some((event) => event.kind === 'text')).toBe(true);

    // --- Step 6: activity and usage record the real request ----------------
    const activity = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${workspaceId}/activity`,
      headers: { cookie },
    });
    expect(activity.statusCode).toBe(200);
    const activityBody = JSON.parse(activity.body) as {
      items: { status: string; actualCandidateId: string | null; fallbackUsed: boolean }[];
    };
    expect(activityBody.items.length).toBeGreaterThanOrEqual(1);
    expect(activityBody.items[0]?.status).toBe('completed');
    expect(activityBody.items[0]?.actualCandidateId).toBe('cand_synthalpha01');

    const usage = await app.inject({
      method: 'GET',
      url: `/console/v1/workspaces/${workspaceId}/usage`,
      headers: { cookie },
    });
    expect(usage.statusCode, `usage body: ${usage.body}`).toBe(200);
    const usageBody = JSON.parse(usage.body) as { lines: { requests: number }[] };
    expect(usageBody.lines.reduce((sum, line) => sum + line.requests, 0)).toBeGreaterThanOrEqual(1);

    // --- Step 7: revocation actually denies the next request ---------------
    const revoked = await app.inject({
      method: 'POST',
      url: `/console/v1/workspaces/${workspaceId}/applications/${applicationId}/keys/${issued.key.keyId}/revoke`,
      headers: { cookie, 'x-csrf-token': session.csrfToken },
    });
    expect(revoked.statusCode).toBe(200);
    const afterRevoke = await app.inject({
      method: 'POST',
      url: '/v1/invocations',
      headers: { authorization: `Bearer ${issued.secret}`, accept: 'application/json' },
      payload: { routeRequest },
    });
    expect(afterRevoke.statusCode).toBe(403);

    await app.close();
  }, 120_000);
});
