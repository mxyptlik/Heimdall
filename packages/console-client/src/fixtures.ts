// Deterministic, redacted fixtures for every console UI state (FE012).
// Fixtures are development data: they are visibly labelled, contain no secrets,
// prompts or real identifiers, and cannot activate silently (see simulation.ts).
import type {
  ActivityDetail,
  ActivityList,
  ApiKeyList,
  ApplicationList,
  AuditList,
  ConnectionList,
  DemoPaymentList,
  DemoPlanList,
  FeatureFlagProjection,
  LimitList,
  MemberList,
  ModelViewList,
  PolicyVersionList,
  Profile,
  SessionContext,
  ToolLibraryList,
  UsageSummary,
  WorkspaceList,
} from '@heimdall/console-contracts';

export const FIXTURE_WS = 'ws_fixture0001';
export const FIXTURE_APP = 'app_fixture001';

export const sessionFixture: SessionContext = {
  accountId: 'acc_fixture001',
  email: 'developer@example.test',
  emailVerified: true,
  principalKind: 'human',
  displayName: 'Fixture Developer',
  workspaces: [{ workspaceId: FIXTURE_WS, name: 'Fixture Workspace', role: 'owner' }],
  expiresAt: '2030-01-01T00:00:00Z',
  csrfToken: 'fixture-csrf-token-000',
};

export const profileFixture: Profile = {
  accountId: 'acc_fixture001',
  fullName: 'Fixture Developer',
  email: 'developer@example.test',
  company: null,
  role: 'engineer',
  intendedUse: null,
  bio: null,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
};

export const workspacesFixture: WorkspaceList = {
  workspaces: [
    {
      workspaceId: FIXTURE_WS,
      name: 'Fixture Workspace',
      role: 'owner',
      status: 'active',
      createdAt: '2026-01-01T00:00:00Z',
      memberCount: 1,
      applicationCount: 1,
    },
  ],
};

export const membersFixture: MemberList = {
  members: [
    {
      membershipId: 'mem_fixture001',
      workspaceId: FIXTURE_WS,
      accountId: 'acc_fixture001',
      email: 'developer@example.test',
      displayName: 'Fixture Developer',
      role: 'owner',
      status: 'active',
      joinedAt: '2026-01-01T00:00:00Z',
      lastActiveAt: null,
    },
  ],
};

export const applicationsFixture: ApplicationList = {
  applications: [
    {
      applicationId: FIXTURE_APP,
      workspaceId: FIXTURE_WS,
      name: 'Fixture Coding Agent',
      profile: 'coding-agent',
      environment: 'development',
      policyVersion: 'pol_fixture0001',
      status: 'active',
      createdAt: '2026-01-01T00:00:00Z',
      updatedAt: '2026-01-01T00:00:00Z',
      revision: 1,
    },
  ],
};

export const keysFixture: ApiKeyList = {
  keys: [
    {
      keyId: 'key_fixture001',
      publicId: 'pub_fixture001',
      prefix: 'hk_dev_',
      name: 'fixture-key',
      workspaceId: FIXTURE_WS,
      applicationId: FIXTURE_APP,
      createdAt: '2026-01-01T00:00:00Z',
      expiresAt: null,
      lastUsedAt: null,
      status: 'active',
      createdByAccountId: 'acc_fixture001',
    },
  ],
};

export const policiesFixture: PolicyVersionList = {
  versions: [
    {
      policyId: 'pol_fixture0001',
      workspaceId: FIXTURE_WS,
      version: 'v1',
      active: true,
      rule: { quality: { reference: 'fixture-baseline', maxRegression: '0.05' } },
      createdAt: '2026-01-01T00:00:00Z',
      createdByAccountId: 'acc_fixture001',
      parentVersion: null,
    },
  ],
  activeVersion: 'v1',
};

export const modelsFixture: ModelViewList = {
  models: [
    {
      candidateId: 'cand_fixture001',
      displayName: 'Fixture Strong Model',
      provider: 'fixture-hosted',
      revision: 'rev_fixture001',
      availability: 'available',
      modalities: { text: 'verified', image: 'verified' },
      contextTokens: 200000,
      price: {
        currency: 'USD',
        unit: 'per_million_tokens',
        inputPerMillion: '3.00',
        outputPerMillion: '15.00',
        effectiveAt: '2026-01-01T00:00:00Z',
        evidence: 'price',
      },
      evidenceStatus: {
        quality: 'measured',
        latency: 'measured',
        successRate: 'measured',
        stale: false,
      },
    },
    {
      candidateId: 'cand_fixture002',
      displayName: 'Fixture Unknown Model',
      availability: 'unknown',
      unavailableReasons: ['evidence_not_measured'],
      modalities: { text: 'unknown' },
      contextTokens: null,
      price: null,
      evidenceStatus: {
        quality: 'unknown',
        latency: 'unknown',
        successRate: 'unknown',
        stale: false,
      },
    },
  ],
  catalogStatus: 'fixture',
};

export const toolsFixture: ToolLibraryList = {
  tools: [
    {
      toolId: 'read_file',
      workspaceId: FIXTURE_WS,
      version: 'v1',
      description: 'Read a file from the workspace.',
      inputSchema: { type: 'object', properties: { path: { type: 'string' } }, required: ['path'] },
      sideEffect: 'read',
      essential: true,
      createdAt: '2026-01-01T00:00:00Z',
      revision: 1,
    },
  ],
};

export const activityFixture: ActivityList = {
  items: [
    {
      requestId: 'req_fixture001',
      workspaceId: FIXTURE_WS,
      applicationId: FIXTURE_APP,
      keyPublicId: 'pub_fixture001',
      status: 'completed',
      selectedCandidateId: 'cand_fixture001',
      actualCandidateId: 'cand_fixture001',
      fallbackUsed: false,
      startedAt: '2026-01-01T00:00:00Z',
      durationMs: 812,
      selectedToolIds: ['read_file'],
      outcome: null,
      contentRetained: false,
    },
    {
      requestId: 'req_fixture002',
      workspaceId: FIXTURE_WS,
      applicationId: FIXTURE_APP,
      keyPublicId: 'pub_fixture001',
      status: 'rejected',
      selectedCandidateId: null,
      actualCandidateId: null,
      fallbackUsed: false,
      startedAt: '2026-01-01T00:05:00Z',
      durationMs: 12,
      selectedToolIds: [],
      outcome: null,
      contentRetained: false,
    },
  ],
};

export const activityDetailFixture: ActivityDetail = {
  item: activityFixture.items[0]!,
  decisionId: 'dec_fixture001',
  attempts: [
    {
      attemptId: 'att_fixture001',
      candidateId: 'cand_fixture001',
      status: 'completed',
      startedAt: '2026-01-01T00:00:00Z',
      durationMs: 800,
      inputTokens: 120,
      outputTokens: 40,
      certainty: 'completed',
    },
  ],
  reasonCodes: ['model_selected', 'fallbacks_0'],
  policyVersion: 'v1',
  catalogRevision: 'rev_fixture001',
  costCertainty: 'confirmed',
  estimatedCostMinor: '0.0009',
  confirmedCostMinor: '0.0009',
  currency: 'USD',
};

export const usageFixture: UsageSummary = {
  workspaceId: FIXTURE_WS,
  from: '2026-01-01T00:00:00Z',
  to: '2026-01-02T00:00:00Z',
  timezone: 'UTC',
  currency: 'USD',
  lines: [
    {
      dimension: 'model',
      key: 'cand_fixture001',
      requests: 1,
      inputTokens: 120,
      outputTokens: 40,
      estimatedMinor: '0.0009',
      reservedMinor: '0.0010',
      confirmedMinor: '0.0009',
      uncertainMinor: '0',
      classifierMinor: null,
    },
  ],
  unknownCostRequests: 0,
};

export const limitsFixture: LimitList = {
  limits: [
    {
      limitId: 'lim_fixture001',
      workspaceId: FIXTURE_WS,
      kind: 'hard-cap',
      scope: 'workspace',
      scopeId: null,
      currency: 'USD',
      amountMinor: '2000',
      enforced: true,
    },
  ],
};

export const connectionsFixture: ConnectionList = {
  connections: [
    {
      connectionId: 'con_fixture001',
      workspaceId: FIXTURE_WS,
      provider: 'openrouter',
      label: 'Fixture OpenRouter',
      baseUrl: null,
      models: ['fixture-hosted/strong'],
      status: 'ready',
      fundingMode: 'byok',
      secretVersion: 1,
      createdAt: '2026-01-01T00:00:00Z',
      lastTestedAt: null,
      lastTestResult: null,
    },
  ],
};

export const demoPlansFixture: DemoPlanList = {
  plans: [
    { planId: 'demo-free', name: 'Demo Free', description: 'Illustrative only.', demoOnly: true },
    { planId: 'demo-team', name: 'Demo Team', description: 'Illustrative only.', demoOnly: true },
  ],
  notice: 'Demo billing — no charge. Illustrative plans, not published pricing.',
};

export const demoPaymentsFixture: DemoPaymentList = {
  payments: [
    {
      paymentId: 'pay_fixture001',
      kind: 'top-up',
      amountMinor: '500',
      currency: 'USD',
      status: 'succeeded',
      createdAt: '2026-01-01T00:00:00Z',
      demoOnly: true,
      idempotencyKey: 'demo-1',
    },
  ],
  demoBalanceMinor: '500',
  currency: 'USD',
  notice: 'Demo billing — no charge.',
};

export const auditFixture: AuditList = {
  events: [
    {
      auditId: 'aud_fixture001',
      workspaceId: FIXTURE_WS,
      actorAccountId: 'acc_fixture001',
      action: 'policy.published',
      resourceType: 'policy',
      resourceId: 'pol_fixture0001',
      at: '2026-01-01T00:00:00Z',
      summary: 'Published policy v1',
    },
  ],
};

export const flagsFixture: FeatureFlagProjection = {
  flags: [
    { flagId: 'mock-billing', enabled: true, source: 'default', revision: 'flags.v1' },
    {
      flagId: 'platform-funded-inference',
      enabled: false,
      source: 'default',
      revision: 'flags.v1',
    },
  ],
  revision: 'flags.v1',
};

/** Empty-state counterparts: never fabricated success, just zero rows. */
export const emptyFixtures = {
  activity: { items: [] } satisfies ActivityList,
  models: { models: [], catalogStatus: 'unavailable' } satisfies ModelViewList,
  tools: { tools: [] } satisfies ToolLibraryList,
  connections: { connections: [] } satisfies ConnectionList,
  applications: { applications: [] } satisfies ApplicationList,
  members: { members: [] } satisfies MemberList,
  keys: { keys: [] } satisfies ApiKeyList,
};
