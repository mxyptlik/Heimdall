/**
 * LOCAL VISUAL FIXTURE ONLY. This is not a gateway, login service or deployed API.
 * Bind loopback only. No actual credentials, persistence, inference or mutations.
 * Use a separate Next production preview with HEIMDALL_CONSOLE_API_URL pointing here.
 * /fixture/start?mode=populated|empty|error|viewer|denied sets a harmless fixture marker.
 * The real gateway does not recognize this cookie. Every mutation returns 501.
 */
import { createServer } from 'node:http';
const at = '2026-09-27T09:00:00.000Z';
const workspace = { workspaceId: 'ws-visual', name: 'Visual review workspace', role: 'owner' };
const budget = {
  capMinor: '200',
  spentMinor: '0',
  outstandingMinor: '0',
  remainingMinor: '200',
  currency: 'USD',
};
const item = {
  requestId: 'request-visual',
  status: 'interrupted',
  selectedCandidateId: 'fixture/model-a',
  actualCandidateId: 'fixture/model-a',
  fallbackUsed: false,
  startedAt: at,
  finishedAt: at,
  durationMs: 1220,
  selectedToolIds: ['repository.read'],
  policyVersion: 'fixture-v1',
  catalogRevision: 'visual-only',
};
const ticket = {
  ticketId: 'ticket-visual',
  workspaceId: workspace.workspaceId,
  createdByAccountId: 'fixture-account',
  subject: 'Visual fixture: interrupted request',
  category: 'routing',
  status: 'open',
  priority: 'normal',
  unread: true,
  unreadForOperator: true,
  assigneeAccountId: null,
  requestId: item.requestId,
  createdAt: at,
  updatedAt: at,
  messages: [
    {
      messageId: 'message-visual',
      authorKind: 'customer',
      visibility: 'public',
      body: 'Synthetic support message for interface review only. No real request was made.',
      createdAt: at,
    },
  ],
  events: [],
};
const models = ['a', 'b'].map((suffix, index) => ({
  candidateId: `fixture/model-${suffix}`,
  displayName: `Synthetic model ${suffix.toUpperCase()}`,
  provider: 'fixture',
  availability: 'unavailable',
  unavailableReasons: ['Synthetic metadata is not live eligibility evidence'],
  modalities: { text: 'declared', image: 'unknown' },
  contextTokens: index ? null : 64000,
  price: {
    currency: 'USD',
    unit: 'per-million-tokens',
    inputPerMillion: index ? null : '0.25',
    outputPerMillion: index ? null : '1.00',
    effectiveAt: at,
    evidence: 'fixture',
  },
  evidenceStatus: { kinds: ['declared'], observedAt: at, stale: false, unresolvedAlias: false },
}));
function resource(path, empty) {
  const rows = (values) => (empty ? [] : values);
  if (path === '/console/v1/profile')
    return {
      fullName: 'LOCAL FIXTURE — visual review only',
      email: 'local-fixture@example.test',
      company: null,
      role: 'Developer',
      intendedUse: 'Interface review',
      bio: null,
    };
  if (path === '/console/v1/sessions')
    return {
      sessions: rows([
        {
          sessionId: 'session-visual',
          createdAt: at,
          expiresAt: '2026-10-01T09:00:00.000Z',
          lastSeenAt: at,
          userAgent: 'Synthetic local fixture',
        },
      ]),
      currentSessionId: 'session-visual',
    };
  if (path === '/console/v1/operator/overview')
    return { budget, registrationMode: 'invite-only', allowlistCount: 0, checkedAt: at };
  if (path === '/console/v1/operator/budget') return budget;
  if (path === '/console/v1/operator/registration')
    return { mode: 'invite-only', allowlist: [], audit: [] };
  if (path === '/console/v1/operator/flags')
    return {
      declarations: [
        {
          flagId: 'fixture.playground',
          owner: 'visual-fixture',
          description: 'Synthetic feature declaration for visual review only',
          defaultEnabled: true,
          protected: false,
          dependencies: [],
        },
        {
          flagId: 'fixture.authorization',
          owner: 'visual-fixture',
          description: 'Synthetic protected invariant',
          defaultEnabled: true,
          protected: true,
          dependencies: [],
        },
      ],
      rules: rows([
        {
          flagId: 'fixture.playground',
          scope: 'region',
          scopeId: 'fixture-region',
          enabled: false,
          reason: 'Synthetic disabled state',
          revision: 1,
        },
      ]),
    };
  if (path === '/console/v1/operator/support/tickets')
    return { items: rows([ticket]), total: empty ? 0 : 1 };
  if (path === '/console/v1/operator/support/tickets/ticket-visual') return ticket;
  if (path.endsWith('/onboarding'))
    return {
      steps: [
        {
          id: 'key',
          title: 'Issue an API key',
          done: false,
          action: 'Connect your application',
          href: '/console/keys?workspace=ws-visual',
          operatorAction: false,
        },
        {
          id: 'live',
          title: 'Verify a live request',
          done: false,
          action: 'A real provider and classifier are required',
          href: '/console/connections?workspace=ws-visual',
          operatorAction: true,
        },
      ],
      completed: 0,
      total: 2,
      nextStep: 'key',
      liveVerified: false,
      canResume: true,
    };
  if (path.endsWith('/applications'))
    return {
      applications: rows([
        {
          applicationId: 'app-visual',
          name: 'Synthetic coding agent',
          profile: 'coding-agent',
          environment: 'development',
          policyVersion: 'fixture-v1',
          status: 'active',
          revision: 1,
          updatedAt: at,
        },
      ]),
    };
  if (path.endsWith('/keys'))
    return {
      keys: rows([
        {
          keyId: 'key-visual',
          prefix: 'VISUAL_ONLY',
          name: 'Nonfunctional fixture key',
          status: 'revoked',
          createdAt: at,
          expiresAt: null,
          lastUsedAt: null,
        },
      ]),
    };
  if (path.endsWith('/models'))
    return { models: rows(models), catalogStatus: 'fixture', revision: 'visual-only' };
  if (path.endsWith('/policies'))
    return {
      versions: rows([
        {
          version: 'fixture-v1',
          active: true,
          rule: { allowedCandidateIds: ['fixture/model-a'], minimumQuality: 0.8 },
          createdAt: at,
        },
        {
          version: 'fixture-v0',
          active: false,
          rule: {
            allowedCandidateIds: ['fixture/model-a', 'fixture/model-b'],
            minimumQuality: 0.7,
          },
          createdAt: at,
        },
      ]),
      activeVersion: empty ? null : 'fixture-v1',
    };
  if (path.endsWith('/tools'))
    return {
      tools: rows([
        {
          toolId: 'repository.read',
          version: 'fixture-v1',
          description: 'Synthetic repository reader. No tool is executed.',
          inputSchema: {
            type: 'object',
            properties: { path: { type: 'string' } },
            required: ['path'],
          },
          sideEffect: 'read',
          essential: true,
          bundle: 'repository',
          applicationId: 'app-visual',
          createdAt: at,
        },
      ]),
    };
  if (path.endsWith('/readiness'))
    return {
      status: 'not_ready',
      inferenceReady: false,
      accountReady: true,
      checkedAt: at,
      components: [
        {
          id: 'provider',
          state: 'not_ready',
          reasons: ['This isolated fixture has no inference credentials'],
          requiresOperatorAction: false,
        },
        {
          id: 'catalog',
          state: 'not_ready',
          reasons: ['Synthetic profiles cannot establish live eligibility'],
          requiresOperatorAction: true,
        },
      ],
    };
  if (path.endsWith('/connections'))
    return {
      connections: rows([
        {
          connectionId: 'connection-visual',
          provider: 'openrouter',
          label: 'Synthetic disconnected provider',
          models: [],
          status: 'unavailable',
          fundingMode: 'byok',
          secretVersion: 0,
          baseUrl: null,
        },
      ]),
    };
  if (path.endsWith('/activity')) return { items: rows([item]), nextCursor: null };
  if (path.endsWith('/activity/request-visual'))
    return {
      item,
      attempts: [
        {
          attemptId: 'attempt-visual',
          candidateId: item.actualCandidateId,
          status: 'interrupted',
          startedAt: at,
          certainty: 'possibly_started',
        },
      ],
      reasonCodes: ['VISUAL_FIXTURE_ONLY'],
      costCertainty: 'uncertain',
      currency: 'USD',
      estimatedCostMinor: '0.035',
      confirmedCostMinor: null,
    };
  if (path.endsWith('/usage'))
    return {
      from: '2026-09-01T00:00:00.000Z',
      to: '2026-09-28T00:00:00.000Z',
      timezone: 'UTC',
      currency: 'USD',
      lines: rows([
        {
          dimension: 'model',
          key: 'fixture/model-a',
          requests: 1,
          inputTokens: null,
          outputTokens: null,
          estimatedMinor: '0.035',
          reservedMinor: '0.04',
          confirmedMinor: null,
          uncertainMinor: '0.04',
          classifierMinor: null,
          currency: 'USD',
        },
      ]),
      unknownCostRequests: empty ? 0 : 1,
      byFunding: { byok: null },
      demoBalanceMinor: '0',
      demoNotice: 'Synthetic visual fixture. No inference or payment occurred.',
    };
  if (path.endsWith('/limits'))
    return {
      limits: rows([
        {
          limitId: 'limit-visual',
          kind: 'hard-cap',
          scope: 'workspace',
          scopeId: workspace.workspaceId,
          amountMinor: '200',
          currency: 'USD',
          enforced: true,
        },
      ]),
    };
  if (path.endsWith('/billing/history'))
    return {
      payments: rows([
        {
          paymentId: 'payment-visual',
          kind: 'top-up',
          amountMinor: '100',
          currency: 'USD',
          status: 'failed',
          createdAt: at,
          demoOnly: true,
        },
      ]),
      demoBalanceMinor: '0',
      currency: 'USD',
      notice: 'LOCAL VISUAL FIXTURE — no payment or credit occurred.',
    };
  if (path.endsWith('/members'))
    return {
      members: rows([
        {
          membershipId: 'member-visual',
          email: 'local-fixture@example.test',
          displayName: 'Synthetic owner',
          role: 'owner',
          status: 'active',
          joinedAt: at,
        },
        {
          membershipId: 'member-reader',
          email: 'reader@example.test',
          displayName: 'Synthetic viewer',
          role: 'viewer',
          status: 'active',
          joinedAt: at,
        },
      ]),
    };
  if (path.endsWith('/audit'))
    return {
      items: rows([
        {
          eventId: 'audit-visual',
          action: 'visual-fixture',
          resourceType: 'workspace',
          resourceId: workspace.workspaceId,
          actorAccountId: 'fixture-account',
          createdAt: at,
        },
      ]),
    };
  if (path.endsWith('/retention')) return { effective: { activityDays: 30, auditDays: 90 } };
  if (path.endsWith('/data/jobs')) return { jobs: [], closure: null };
  if (path.endsWith('/support/tickets')) return { tickets: rows([ticket]), total: empty ? 0 : 1 };
  if (path.endsWith('/support/tickets/ticket-visual')) return ticket;
  return undefined;
}
createServer((request, response) => {
  const url = new URL(request.url, 'http://127.0.0.1:4181');
  const send = (status, value) => {
    response.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    response.end(JSON.stringify(value));
  };
  if (request.method !== 'GET')
    return send(501, {
      error: {
        message:
          'LOCAL VISUAL FIXTURE ONLY: mutations, authentication and inference are intentionally unavailable.',
      },
    });
  if (url.pathname === '/fixture/start') {
    const mode = ['populated', 'empty', 'error', 'viewer', 'denied'].includes(
      url.searchParams.get('mode'),
    )
      ? url.searchParams.get('mode')
      : 'populated';
    response.writeHead(302, {
      'set-cookie': `heimdall_visual_fixture=${mode}; Path=/; HttpOnly; SameSite=Lax`,
      location: 'http://127.0.0.1:3100/console',
    });
    return response.end();
  }
  if (url.pathname === '/console/v1/auth/methods')
    return send(200, { password: true, google: true, emailDelivery: 'console' });
  const mode = /heimdall_visual_fixture=(\w+)/.exec(request.headers.cookie ?? '')?.[1];
  if (!mode) return send(401, { error: { message: 'No local visual fixture marker.' } });
  if (url.pathname === '/console/v1/session')
    return send(200, {
      accountId: 'fixture-account',
      email: 'local-fixture@example.test',
      emailVerified: true,
      displayName: 'LOCAL FIXTURE — visual review only',
      authMethod: 'password',
      workspaces:
        mode === 'empty' ? [] : [{ ...workspace, role: mode === 'viewer' ? 'viewer' : 'owner' }],
      csrfToken: 'fixture-csrf-not-a-real-token',
    });
  if (mode === 'error')
    return send(503, {
      error: { message: 'Synthetic unavailable-service state for visual review.' },
    });
  if (mode === 'denied' && url.pathname.includes('/operator/'))
    return send(403, { error: { message: 'Synthetic permission refusal.' } });
  const value = resource(url.pathname, mode === 'empty');
  return value === undefined
    ? send(404, { error: { message: 'No fixture is defined for this resource.' } })
    : send(200, value);
}).listen(4181, '127.0.0.1', () =>
  console.log(
    'LOCAL VISUAL FIXTURE ONLY on http://127.0.0.1:4181. No real users, mutations or provider calls.',
  ),
);
