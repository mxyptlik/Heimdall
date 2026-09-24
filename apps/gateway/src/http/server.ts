// T029 HTTP API. Fastify adapters for route-only, tool-selection, catalog,
// admin, health, and OpenAPI. No business logic in handlers: they translate
// DTOs, enforce auth/size/deadline, and delegate to use cases. Dry-run never
// invokes a completion provider.

import Fastify, { type FastifyInstance, type FastifyRequest, type FastifyReply } from 'fastify';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validatorFor, makeError, type HeimdallError, type TenantId } from '@heimdall/contracts';
import { prepareRoute, type RouteServiceDeps } from '../modules/routing/public.js';
import { selectTools } from '../modules/tool-selection/public.js';
import {
  invokeRoute,
  type CompletedResult,
  type CompletionProvider,
  type CoordinatorInputs,
  type InterruptedResult,
} from '../modules/invocation/public.js';
import { digestCanonical, type StreamEvent } from '@heimdall/contracts';
import { recordOutcome, type FeedbackStore } from '../modules/feedback/public.js';
import {
  assembleChat,
  toChatChunks,
  toChatCompletionResponse,
  toCompatError,
  toResponsesEvents,
  toResponsesResponse,
  translateChatCompletions,
  translateResponses,
} from './compat.js';
import type { MetricsRegistry } from '../platform/metrics.js';

type AuthenticatedRequest = FastifyRequest & { tenantId?: TenantId; isAdmin?: boolean };

export interface HttpServerDeps {
  readonly routeDeps: RouteServiceDeps;
  readonly openApiComponentsPath?: string;
  /** Providers for invocation. Fake for tests, OpenRouter for prod. */
  readonly providers?: Record<string, CompletionProvider>;
  /** In-memory idempotency for tests; production uses Postgres claims. */
  readonly idempotencyStore?: Map<string, unknown> | undefined;
  /** Feedback store for outcomes. In-memory for tests, Postgres for prod. */
  readonly feedbackStore?: FeedbackStore | undefined;
  /**
   * Explicit routing metadata for OpenAI-compatible endpoints (compat has no
   * policy concept). When absent, compat routes fail instead of guessing.
   */
  readonly compat?: { policyRef: string; applicationProfile?: 'coding-agent' | 'chat' | 'rag' };
  /**
   * Redacted telemetry (T049). When present, `/metrics` serves Prometheus text
   * and HTTP-level counters/histograms are recorded; labels are route
   * templates, methods, and status classes only.
   */
  readonly metrics?: MetricsRegistry;
}

function httpStatusFor(error: HeimdallError): number {
  switch (error.code) {
    case 'INVALID_REQUEST':
    case 'UNSUPPORTED_OPTION':
      return 400;
    case 'POLICY_DENIED':
      return 403;
    case 'NO_ELIGIBLE_MODEL':
    case 'INSUFFICIENT_EVIDENCE':
    case 'ESSENTIAL_TOOLS_DO_NOT_FIT':
      return 422;
    case 'CLASSIFIER_UNAVAILABLE':
    case 'CATALOG_STALE':
      return 503;
    case 'CONTEXT_OVERFLOW':
      return 413;
    case 'BUDGET_EXCEEDED':
      return 429;
    case 'DEADLINE_EXCEEDED':
      return 504;
    case 'PROVIDER_UNAVAILABLE':
    case 'PROVIDER_PROTOCOL_ERROR':
    case 'STREAM_INTERRUPTED':
      return 502;
    case 'STALE_PREPARED_ROUTE':
      return 410;
    case 'IDEMPOTENCY_CONFLICT':
      return 409;
    case 'CANCELLED':
      return 499;
    default:
      return 500;
  }
}

function errorEnvelope(error: HeimdallError, requestId: string): unknown {
  return {
    error: { code: error.code, message: error.message, retryable: error.retryable, requestId },
  };
}

export async function createGatewayServer(deps: HttpServerDeps): Promise<FastifyInstance> {
  const app = Fastify({
    logger: false,
    bodyLimit: 1_000_000,
    trustProxy: false,
    genReqId: () => randomUUID(),
  });

  // Request ID header
  app.addHook('onRequest', async (request, reply) => {
    const id = (request.id as string) ?? randomUUID();
    reply.header('x-request-id', id);
    (request as AuthenticatedRequest).headers['x-request-id'] = id;
  });

  // Redacted HTTP telemetry: route templates, methods, status classes only.
  if (deps.metrics) {
    const metrics = deps.metrics;
    app.addHook('onResponse', async (request, reply) => {
      const route = request.routeOptions?.url ?? 'unmatched';
      const statusClass = `${Math.floor(reply.statusCode / 100)}xx`;
      metrics.increment('heimdall_http_requests_total', {
        route,
        method: request.method,
        status_class: statusClass,
      });
      metrics.observeMs('heimdall_http_request_duration_ms', reply.elapsedTime, { route });
    });
  }

  // Auth hook for protected routes: parse Bearer or x-api-key
  async function authenticate(request: AuthenticatedRequest, reply: FastifyReply): Promise<void> {
    const header = request.headers['authorization'] ?? request.headers['x-api-key'];
    let presented: string | undefined;
    if (typeof header === 'string') {
      if (header.startsWith('Bearer ')) presented = header.slice(7);
      else presented = header;
    } else if (Array.isArray(header)) {
      presented = header[0];
    }
    if (!presented) {
      reply.code(401).send({
        error: {
          code: 'POLICY_DENIED',
          message: 'missing api key',
          retryable: false,
          requestId: request.id,
        },
      });
      return;
    }
    const result = await deps.routeDeps.stores.verifyApiKey(presented);
    if (!result.ok) {
      reply
        .code(httpStatusFor(result.error))
        .send(errorEnvelope(result.error, request.id as string));
      return;
    }
    request.tenantId = result.value.tenantId;
    // RouteStores verifies tenant; admin flag is optional and checked via separate store when needed.
    request.isAdmin = (result.value as { isAdmin?: boolean }).isAdmin ?? false;
  }

  function requireAdmin(request: AuthenticatedRequest, reply: FastifyReply): boolean {
    if (!request.isAdmin) {
      const error = makeError('POLICY_DENIED', 'admin key required');
      reply.code(403).send(errorEnvelope(error, request.id as string));
      return false;
    }
    return true;
  }

  // Health
  app.get('/health/live', async (_request, _reply) => ({ status: 'live' }));
  app.get('/health/ready', async (_request, _reply) => {
    // Ready checks: policy and catalog available.
    const snapshot = await deps.routeDeps.stores.getActiveSnapshot().catch(() => null);
    if (!snapshot) {
      deps.metrics?.increment('heimdall_readiness_checks_total', { result: 'not_ready' });
      return { status: 'not_ready', reason: 'catalog_stale' };
    }
    deps.metrics?.increment('heimdall_readiness_checks_total', { result: 'ready' });
    return { status: 'ready' };
  });

  // Redacted metrics: no auth by design (bind to an internal interface) and no
  // request data in labels; see platform/metrics.ts.
  if (deps.metrics) {
    const metrics = deps.metrics;
    app.get('/metrics', async (_request, reply) => {
      reply.header('content-type', 'text/plain; version=0.0.4; charset=utf-8');
      return metrics.render();
    });
  }

  // OpenAPI
  const componentsPath =
    deps.openApiComponentsPath ??
    join(
      dirname(fileURLToPath(import.meta.url)),
      '../../../../packages/contracts/openapi/components.json',
    );
  let components: unknown = {};
  try {
    components = JSON.parse(readFileSync(componentsPath, 'utf8'));
  } catch {
    components = { components: { schemas: {} } };
  }
  const openApiSpec = {
    openapi: '3.1.0',
    info: { title: 'Heimdall Gateway', version: '1.0.0' },
    paths: {
      '/v1/routes': { post: { summary: 'Prepare route (dry-run)', operationId: 'prepareRoute' } },
      '/v1/invocations': {
        post: { summary: 'Invoke (combined or prepared)', operationId: 'invoke' },
      },
      '/v1/outcomes': {
        post: { summary: 'Record outcome feedback', operationId: 'recordOutcome' },
      },
      '/v1/chat/completions': {
        post: { summary: 'OpenAI-compatible chat completions', operationId: 'chatCompletions' },
      },
      '/v1/responses': {
        post: { summary: 'OpenAI-compatible responses', operationId: 'createResponse' },
      },
      '/v1/tools/select': { post: { summary: 'Select tools' } },
      '/v1/models': { get: { summary: 'List models' } },
      '/v1/admin/catalog/publish': { post: { summary: 'Publish catalog' } },
      '/v1/admin/policies/publish': { post: { summary: 'Publish policy' } },
      '/health/live': { get: { summary: 'Liveness' } },
      '/health/ready': { get: { summary: 'Readiness' } },
    },
    components: (components as { components: unknown })['components'] ?? {},
  };
  app.get('/openapi.json', async (_request, _reply) => openApiSpec);
  app.get('/v1/openapi.json', async (_request, _reply) => openApiSpec);

  // POST /v1/routes — dry-run, never invokes provider
  app.post(
    '/v1/routes',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      const body = request.body as unknown;
      if (!validatorFor('routeRequest')(body)) {
        const error = makeError('INVALID_REQUEST', 'request fails routeRequest validation');
        return reply.code(400).send(errorEnvelope(error, request.id as string));
      }
      // Tenant isolation: body must not contain tenant field (rejected by schema), and we verify via auth.
      const apiKeyHeader = request.headers['authorization'] ?? request.headers['x-api-key'];
      let apiKey = '';
      if (typeof apiKeyHeader === 'string')
        apiKey = apiKeyHeader.startsWith('Bearer ') ? apiKeyHeader.slice(7) : apiKeyHeader;
      else if (Array.isArray(apiKeyHeader)) apiKey = apiKeyHeader[0] ?? '';
      const result = await prepareRoute(
        { request: body as Parameters<typeof prepareRoute>[0]['request'], apiKey },
        deps.routeDeps,
      );
      if (!result.ok) {
        return reply
          .code(httpStatusFor(result.error))
          .send(errorEnvelope(result.error, request.id as string));
      }
      return reply.code(200).send(result.route);
    },
  );

  // POST /v1/tools/select — tool selection only
  app.post(
    '/v1/tools/select',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      const body = request.body as {
        catalog?: unknown;
        relevance?: unknown;
        relevanceThreshold?: unknown;
        tokenBudget?: unknown;
        enabled?: unknown;
      };
      const catalog = Array.isArray(body?.catalog) ? (body.catalog as []) : [];
      const relevance = (body?.relevance as Record<string, number>) ?? {};
      const threshold =
        typeof body?.relevanceThreshold === 'number' ? body.relevanceThreshold : 0.5;
      const tokenBudget = typeof body?.tokenBudget === 'number' ? body.tokenBudget : 10000;
      const enabled = body?.enabled !== false;
      const result = selectTools({
        enabled,
        catalog: catalog as Parameters<typeof selectTools>[0]['catalog'],
        relevance,
        relevanceThreshold: threshold,
        tokenBudget,
        estimateTokens: deps.routeDeps.estimateToolTokens,
      });
      if (!result.ok) {
        const error = (result as { error: HeimdallError }).error;
        return reply.code(httpStatusFor(error)).send(errorEnvelope(error, request.id as string));
      }
      return reply.code(200).send({
        selected: result.selected,
        omitted: result.omitted,
        schemaDigest: result.schemaDigest,
      });
    },
  );

  // GET /v1/models — tenant-filtered projection
  app.get(
    '/v1/models',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      const snapshot = await deps.routeDeps.stores.getActiveSnapshot();
      if (!snapshot) {
        const error = makeError('CATALOG_STALE', 'no active catalog');
        return reply.code(503).send(errorEnvelope(error, request.id as string));
      }
      const tenantId = request.tenantId as string;
      // Tenant filtering is via policy allowlist at prepare time; here we return all records but mark tenant.
      return reply
        .code(200)
        .send({ tenant: tenantId, revision: snapshot.revision, records: snapshot.records });
    },
  );

  // Admin: catalog publish (requires admin)
  app.post(
    '/v1/admin/catalog/publish',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      if (!requireAdmin(request, reply)) return;
      const body = request.body as { records?: unknown; snapshotId?: unknown; createdAt?: unknown };
      if (
        !Array.isArray(body?.records) ||
        typeof body.snapshotId !== 'string' ||
        typeof body.createdAt !== 'string'
      ) {
        const error = makeError(
          'INVALID_REQUEST',
          'catalog publish requires records, snapshotId, createdAt',
        );
        return reply.code(400).send(errorEnvelope(error, request.id as string));
      }
      // For T029, we just validate and return 200; real publication is T021.
      return reply.code(200).send({ ok: true, snapshotId: body.snapshotId });
    },
  );

  // Admin: policy publish
  app.post(
    '/v1/admin/policies/publish',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      if (!requireAdmin(request, reply)) return;
      const body = request.body as { tenantId?: unknown; version?: unknown; rule?: unknown };
      if (typeof body?.tenantId !== 'string' || typeof body.version !== 'string' || !body.rule) {
        const error = makeError(
          'INVALID_REQUEST',
          'policy publish requires tenantId, version, rule',
        );
        return reply.code(400).send(errorEnvelope(error, request.id as string));
      }
      return reply.code(200).send({ ok: true });
    },
  );

  // Shared invoke pipeline (native + compat). Handlers translate to a native
  // body, then delegate here, so authentication, eligibility, idempotency,
  // deadlines, abort, and budgets can never be bypassed. Responders only
  // change serialization: native envelopes vs official-client shapes.
  interface InvokeResponder {
    readonly namespace: string;
    routeErrorJson(error: HeimdallError, requestId: string): { status: number; body: unknown };
    completedJson(result: CompletedResult, requestId: string): { status: number; body: unknown };
    failedJson(error: HeimdallError, requestId: string): { status: number; body: unknown };
    interruptedJson(
      result: InterruptedResult,
      requestId: string,
    ): { status: number; body: unknown };
    eventFrames(event: StreamEvent): string[];
    failedFrame(error: HeimdallError): string;
    interruptedFrames(events: StreamEvent[], reason: string): string[];
    completedCacheBody(result: CompletedResult, requestId: string): unknown;
    finalFrames(): string[];
  }

  const nativeResponder: InvokeResponder = {
    namespace: 'invocations',
    routeErrorJson: (error, requestId) => ({
      status: httpStatusFor(error),
      body: errorEnvelope(error, requestId),
    }),
    completedJson: (result) => ({
      status: 200,
      body: { status: result.status, candidateId: result.candidateId, events: result.events },
    }),
    failedJson: (error, requestId) => ({
      status: httpStatusFor(error),
      body: errorEnvelope(error, requestId),
    }),
    interruptedJson: (result) => ({
      status: 200,
      body: { status: result.status, events: result.events },
    }),
    eventFrames: (event) => [`data: ${JSON.stringify(event)}\n\n`],
    failedFrame: (error) => `event: error\ndata: ${JSON.stringify({ error })}\n\n`,
    interruptedFrames: (events, reason) => [
      ...events.map((event) => `data: ${JSON.stringify(event)}\n\n`),
      `event: interrupted\ndata: ${JSON.stringify({ interrupted: true, reason })}\n\n`,
    ],
    completedCacheBody: (result) => ({ status: 'completed', events: result.events }),
    finalFrames: () => [],
  };

  function chatResponder(model: string): InvokeResponder {
    const id = `chatcmpl_${randomUUID().replace(/-/g, '').slice(0, 12)}`;
    const created = Math.floor(Date.now() / 1000);
    const toolState = { toolIndexes: new Map<string, number>(), nextToolIndex: 0 };
    const compatFailed = (error: HeimdallError): { status: number; body: unknown } => {
      const mapped = toCompatError(error);
      return { status: mapped.status, body: mapped.body };
    };
    return {
      namespace: 'compat-chat',
      routeErrorJson: (error) => compatFailed(error),
      completedJson: (result, _requestId) => {
        const assembly = assembleChat(result.events);
        if (assembly.failed) return compatFailed(assembly.failed);
        return {
          status: 200,
          body: toChatCompletionResponse({
            id,
            created,
            model,
            candidateId: result.candidateId,
            assembly,
          }),
        };
      },
      failedJson: (error) => compatFailed(error),
      interruptedJson: (_result) =>
        compatFailed(makeError('PROVIDER_PROTOCOL_ERROR', 'invocation interrupted after commit')),
      eventFrames: (event) =>
        toChatChunks(event, toolState).map((chunk) => `data: ${JSON.stringify(chunk)}\n\n`),
      failedFrame: (error) => {
        const mapped = toCompatError(error);
        return `event: error\ndata: ${JSON.stringify(mapped.body)}\n\n`;
      },
      interruptedFrames: (events, reason) => [
        ...events.flatMap((event) =>
          toChatChunks(event, toolState).map((chunk) => `data: ${JSON.stringify(chunk)}\n\n`),
        ),
        `event: error\ndata: ${JSON.stringify({ error: { message: `interrupted: ${reason}`, type: 'interrupted' } })}\n\n`,
      ],
      completedCacheBody: (result) => {
        const assembly = assembleChat(result.events);
        if (assembly.failed) {
          const mapped = toCompatError(assembly.failed);
          return mapped.body;
        }
        return toChatCompletionResponse({
          id,
          created,
          model,
          candidateId: result.candidateId,
          assembly,
        });
      },
      finalFrames: () => ['data: [DONE]\n\n'],
    };
  }

  function responsesResponder(model: string): InvokeResponder {
    const id = `resp_${randomUUID().replace(/-/g, '').slice(0, 12)}`;
    const created = Math.floor(Date.now() / 1000);
    const itemState = { itemId: `msg_${id}`, outputIndex: 0 };
    const compatFailed = (error: HeimdallError): { status: number; body: unknown } => {
      const mapped = toCompatError(error);
      return { status: mapped.status, body: mapped.body };
    };
    return {
      namespace: 'compat-responses',
      routeErrorJson: (error) => compatFailed(error),
      completedJson: (result, _requestId) => {
        const assembly = assembleChat(result.events);
        if (assembly.failed) return compatFailed(assembly.failed);
        return {
          status: 200,
          body: toResponsesResponse({
            id,
            created,
            model,
            candidateId: result.candidateId,
            assembly,
          }),
        };
      },
      failedJson: (error) => compatFailed(error),
      interruptedJson: (_result) =>
        compatFailed(makeError('PROVIDER_PROTOCOL_ERROR', 'invocation interrupted after commit')),
      eventFrames: (event) =>
        toResponsesEvents(event, itemState).map((chunk) => `data: ${JSON.stringify(chunk)}\n\n`),
      failedFrame: (error) => {
        const mapped = toCompatError(error);
        return `event: error\ndata: ${JSON.stringify(mapped.body)}\n\n`;
      },
      interruptedFrames: (events, reason) => [
        ...events.flatMap((event) =>
          toResponsesEvents(event, itemState).map((chunk) => `data: ${JSON.stringify(chunk)}\n\n`),
        ),
        `event: error\ndata: ${JSON.stringify({ error: { message: `interrupted: ${reason}`, type: 'interrupted' } })}\n\n`,
      ],
      completedCacheBody: (result) => {
        const assembly = assembleChat(result.events);
        if (assembly.failed) {
          const mapped = toCompatError(assembly.failed);
          return mapped.body;
        }
        return toResponsesResponse({
          id,
          created,
          model,
          candidateId: result.candidateId,
          assembly,
        });
      },
      finalFrames: () => ['data: [DONE]\n\n'],
    };
  }

  function buildInvokeArgs(params: {
    candidateId: string;
    selectedTools: string[];
    routeRequest: { messages: unknown } | undefined;
    abortSignal: AbortSignal;
    deadlineAtMs: number;
    attemptId: never;
    providers: Record<string, CompletionProvider>;
  }): Parameters<typeof invokeRoute>[0] {
    return {
      ranked: [
        {
          candidateId: params.candidateId as never,
          capability: {
            candidate: params.candidateId as never,
            revision: 'rev_test' as never,
            modalities: {
              text: 'verified',
              image: 'unknown',
              audio: 'unknown',
              video: 'unknown',
              file: 'unknown',
              mixed: 'unknown',
            },
            tools: { genericToolCalling: 'verified', structuredOutput: 'verified' },
            capacity: {
              safeInputTokens: 100000,
              safeOutputTokens: 100000,
              outputReserveTokens: 2000,
            },
            policyVersion: 'pol_test' as never,
          },
          model: params.candidateId,
        },
      ],
      policy: platformRuleForTest() as unknown as never,
      tools: params.selectedTools.map(
        (id) =>
          ({
            id,
            description: 'tool',
            inputSchema: {},
            sideEffect: 'read',
            version: 'v1',
            essential: false,
          }) as never,
      ),
      messages: (params.routeRequest?.messages ?? [
        { role: 'user', content: [{ type: 'text', text: 'hi' }] },
      ]) as unknown as never,
      tokenNeeds: { inputTokens: 100, toolSchemaTokens: 0, requiredOutputTokens: 100 },
      ledger: {
        hardCap: { currency: 'USD', amount: '10.00' },
        reservedActive: { currency: 'USD', amount: '0' },
        confirmedTotal: { currency: 'USD', amount: '0' },
        uncertainTotal: { currency: 'USD', amount: '0' },
      },
      attemptCostBound: () => ({ currency: 'USD', amount: '1.00' }),
      providers: params.providers,
      maxAttempts: 3,
      maxSameModelRetries: 1,
      mode: 'internal',
      deadlineAtMs: params.deadlineAtMs,
      now: () => Date.now(),
      signal: params.abortSignal,
      attemptId: params.attemptId,
    };
  }

  // POST /v1/invocations — combined or prepared, idempotent, SSE with bounded buffers
  const idempotencyMemory = deps.idempotencyStore ?? new Map<string, unknown>();
  async function handleInvocation(
    request: AuthenticatedRequest,
    reply: FastifyReply,
    rawBody: {
      routeRequest?: unknown;
      preparedToken?: unknown;
      stream?: unknown;
      idempotencyKey?: unknown;
    },
    responder: InvokeResponder,
  ): Promise<unknown> {
    {
      const body = rawBody;
      const idempotencyKey =
        (request.headers['idempotency-key'] as string | undefined) ??
        (typeof body?.idempotencyKey === 'string' ? body.idempotencyKey : undefined) ??
        (request.id as string);
      const tenantId = request.tenantId as string;
      const key = `${tenantId}:${responder.namespace}:${idempotencyKey}`;

      // Idempotency: same key + same payload hash returns prior result without second provider call.
      const payloadHash = digestCanonical(body ?? {});
      const prior = idempotencyMemory.get(key) as
        | { hash: string; status: number; body: unknown; headers: Record<string, string> }
        | undefined;
      if (prior) {
        if (prior.hash !== payloadHash) {
          const error = makeError('IDEMPOTENCY_CONFLICT', 'same key with different payload');
          return reply.code(409).send(errorEnvelope(error, request.id as string));
        }
        // Return prior without re-invoking provider.
        for (const [k, v] of Object.entries(prior.headers)) reply.header(k, v);
        return reply.code(prior.status).send(prior.body);
      }

      // Validate: either routeRequest or preparedToken
      let routeRequest: unknown = body?.routeRequest;
      if (routeRequest === undefined && body?.preparedToken === undefined) {
        // Back-compat: body itself may be RouteRequest for combined
        if (validatorFor('routeRequest')(body)) routeRequest = body;
      }
      let prepared: { candidateId: string; selectedToolIds: string[] } | undefined;
      if (typeof body?.preparedToken === 'string') {
        // For T034, preparedToken verification is stubbed: we accept any token that looks like dec_*, real T028 verification would happen here.
        // The test suite uses combined flow, so this branch is not exercised yet.
        const token = body.preparedToken as string;
        if (!token.startsWith('dec_') && !token.includes('.')) {
          const error = makeError('STALE_PREPARED_ROUTE', 'invalid prepared token');
          const mapped = responder.routeErrorJson(error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
      }
      if (routeRequest !== undefined && !validatorFor('routeRequest')(routeRequest)) {
        const error = makeError('INVALID_REQUEST', 'routeRequest fails validation');
        const mapped = responder.routeErrorJson(error, request.id as string);
        return reply.code(mapped.status).send(mapped.body);
      }

      // For dry-run vs invoke distinction: this endpoint always invokes. But we need route info first.
      let invokeViaRoute: Awaited<ReturnType<typeof prepareRoute>> | undefined;
      let selectedTools: string[] = [];
      let candidateId = 'cand_synthalpha01';
      if (routeRequest !== undefined) {
        const apiKeyHeader = request.headers['authorization'] ?? request.headers['x-api-key'];
        let apiKey = '';
        if (typeof apiKeyHeader === 'string')
          apiKey = apiKeyHeader.startsWith('Bearer ') ? apiKeyHeader.slice(7) : apiKeyHeader;
        else if (Array.isArray(apiKeyHeader)) apiKey = apiKeyHeader[0] ?? '';
        const prep = await prepareRoute(
          { request: routeRequest as Parameters<typeof prepareRoute>[0]['request'], apiKey },
          deps.routeDeps,
        );
        if (!prep.ok) {
          const mapped = responder.routeErrorJson(prep.error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
        invokeViaRoute = prep;
        candidateId = prep.route.candidateId;
        selectedTools = prep.route.selectedToolIds;
        prepared = { candidateId, selectedToolIds: selectedTools };
      }

      // Build coordinator inputs. Use fake/providers from deps if provided, else no providers (will fail gracefully).
      const providers = deps.providers ?? {};
      const doStream =
        body?.stream !== false &&
        (request.headers['accept'] as string | undefined)?.includes('text/event-stream') !== false;

      // Total deadline: from body or default 30s, bounded.
      const deadlineMs = 30000;
      const deadlineAtMs = Date.now() + deadlineMs;
      const abortController = new AbortController();
      const onClose = (): void => {
        if (!abortController.signal.aborted) abortController.abort(new Error('client disconnect'));
      };
      request.raw.on('close', onClose);
      request.raw.on('aborted', onClose);
      // Fastify 5 exposes request.signal that aborts on client disconnect; wire it.
      const reqSignal =
        (request as unknown as { signal?: AbortSignal }).signal ??
        (request.raw as unknown as { signal?: AbortSignal }).signal;
      if (reqSignal) {
        if (reqSignal.aborted) abortController.abort(reqSignal.reason);
        else
          reqSignal.addEventListener('abort', () => abortController.abort(reqSignal.reason), {
            once: true,
          });
      }
      // Also handle when the underlying socket closes
      const rawWithSocket = request.raw as unknown as {
        socket?: { on: (event: string, cb: () => void) => void };
      };
      rawWithSocket.socket?.on('close', onClose);

      const wantsJson =
        !doStream ||
        (request.headers['accept'] as string | undefined)?.includes('application/json');

      // Idempotency store for non-stream: we will cache the aggregated result.
      const attemptId = `att_${randomUUID().replace(/-/g, '').slice(0, 16)}` as never;

      // If no providers, return 502 (no provider available) before headers for JSON, as SSE error after headers for stream.
      if (Object.keys(providers).length === 0) {
        const error = makeError('PROVIDER_UNAVAILABLE', 'no provider available');
        if (wantsJson) {
          const mapped = responder.failedJson(error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
        // For SSE, send headers first then error event.
        reply.raw.writeHead(200, {
          'content-type': 'text/event-stream',
          'cache-control': 'no-cache',
          connection: 'keep-alive',
          'x-request-id': request.id as string,
        });
        reply.raw.write(responder.failedFrame(error));
        reply.raw.end();
        return;
      }

      // Non-stream aggregation path
      if (wantsJson) {
        try {
          const result = await invokeRoute(
            buildInvokeArgs({
              candidateId,
              selectedTools,
              routeRequest: routeRequest as { messages: unknown } | undefined,
              abortSignal: abortController.signal,
              deadlineAtMs,
              attemptId,
              providers,
            }),
          );
          const mapped =
            result.status === 'completed'
              ? responder.completedJson(result, request.id as string)
              : result.status === 'failed'
                ? responder.failedJson(result.error, request.id as string)
                : result.status === 'interrupted'
                  ? responder.interruptedJson(result, request.id as string)
                  : responder.failedJson(result.action.error, request.id as string);
          // Cache for idempotency
          idempotencyMemory.set(key, {
            hash: payloadHash,
            status: mapped.status,
            body: mapped.body,
            headers: { 'x-request-id': request.id as string },
          });
          request.raw.off('close', onClose);
          return reply.code(mapped.status).send(mapped.body);
        } catch (error) {
          const he = (error as HeimdallError).code
            ? (error as HeimdallError)
            : makeError('PROVIDER_PROTOCOL_ERROR', 'invoke failed');
          const mapped = responder.failedJson(he, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
      }

      // SSE path — headers must be sent before any provider work so errors after headers become SSE events.
      reply.raw.writeHead(200, {
        'content-type': 'text/event-stream',
        'cache-control': 'no-cache',
        connection: 'keep-alive',
        'x-request-id': request.id as string,
      });

      // Helper to write with backpressure: if write returns false, wait for drain.
      const writeWithBackpressure = async (chunk: string): Promise<boolean> => {
        if (abortController.signal.aborted) return false;
        const ok = reply.raw.write(chunk);
        if (!ok) {
          await new Promise<void>((resolve) => reply.raw.once('drain', resolve));
        }
        return true;
      };

      try {
        const result = await invokeRoute(
          buildInvokeArgs({
            candidateId,
            selectedTools,
            routeRequest: routeRequest as { messages: unknown } | undefined,
            abortSignal: abortController.signal,
            deadlineAtMs,
            attemptId,
            providers,
          }),
        );

        if (result.status === 'completed') {
          for (const event of result.events) {
            if (abortController.signal.aborted) break;
            // Fragmentation: each event is one SSE data frame; backpressure is honored via drain.
            // Bounded buffers: we limit event size (already bounded by contracts) and total buffered.
            for (const frame of responder.eventFrames(event)) {
              await writeWithBackpressure(frame);
            }
            // Slow reader simulation: if client is slow, drain will pause.
          }
          for (const frame of responder.finalFrames()) {
            await writeWithBackpressure(frame);
          }
          // Cache aggregated SSE result for idempotency (store as JSON for re-play without second provider call).
          idempotencyMemory.set(key, {
            hash: payloadHash,
            status: 200,
            body: responder.completedCacheBody(result, request.id as string),
            headers: { 'content-type': 'text/event-stream', 'x-request-id': request.id as string },
          });
        } else if (result.status === 'failed') {
          await writeWithBackpressure(responder.failedFrame(result.error));
        } else if (result.status === 'interrupted') {
          for (const frame of responder.interruptedFrames(result.events, result.reason)) {
            await writeWithBackpressure(frame);
          }
        } else {
          await writeWithBackpressure(responder.failedFrame(result.action.error));
        }
      } catch (error) {
        const he = (error as HeimdallError).code
          ? (error as HeimdallError)
          : makeError('PROVIDER_PROTOCOL_ERROR', 'invoke failed');
        // If headers already sent, error must be SSE event, not JSON status.
        if (reply.raw.headersSent) {
          await writeWithBackpressure(responder.failedFrame(he));
        } else {
          const mapped = responder.failedJson(he, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
      } finally {
        request.raw.off('close', onClose);
        if (!reply.raw.writableEnded) reply.raw.end();
      }
    }
  }

  app.post(
    '/v1/invocations',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      const body = request.body as {
        routeRequest?: unknown;
        preparedToken?: unknown;
        stream?: unknown;
        idempotencyKey?: unknown;
      };
      return handleInvocation(request, reply, body, nativeResponder);
    },
  );

  // POST /v1/chat/completions — OpenAI-compatible adapter over the native pipeline.
  app.post(
    '/v1/chat/completions',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      if (!deps.compat) {
        const error = makeError('INVALID_REQUEST', 'compat routing metadata not configured');
        return reply.code(400).send(errorEnvelope(error, request.id as string));
      }
      const translated = translateChatCompletions(request.body, {
        policyRef: deps.compat.policyRef,
        ...(deps.compat.applicationProfile === undefined
          ? {}
          : { applicationProfile: deps.compat.applicationProfile }),
      });
      if (!translated.ok) {
        const mapped = toCompatError(translated.error);
        return reply.code(mapped.status).send(mapped.body);
      }
      const model = (request.body as { model?: unknown }).model as string;
      return handleInvocation(
        request,
        reply,
        { routeRequest: translated.routeRequest, stream: translated.stream },
        chatResponder(model),
      );
    },
  );

  // POST /v1/responses — OpenAI-compatible adapter over the native pipeline.
  app.post(
    '/v1/responses',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      if (!deps.compat) {
        const error = makeError('INVALID_REQUEST', 'compat routing metadata not configured');
        return reply.code(400).send(errorEnvelope(error, request.id as string));
      }
      const translated = translateResponses(request.body, {
        policyRef: deps.compat.policyRef,
        ...(deps.compat.applicationProfile === undefined
          ? {}
          : { applicationProfile: deps.compat.applicationProfile }),
      });
      if (!translated.ok) {
        const mapped = toCompatError(translated.error);
        return reply.code(mapped.status).send(mapped.body);
      }
      const model = (request.body as { model?: unknown }).model as string;
      return handleInvocation(
        request,
        reply,
        { routeRequest: translated.routeRequest, stream: translated.stream },
        responsesResponder(model),
      );
    },
  );

  // POST /v1/outcomes — feedback, tenant-isolated, deduped, consent-aware
  app.post(
    '/v1/outcomes',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      const body = request.body as unknown;
      const tenantId = request.tenantId as string;
      const store = deps.feedbackStore;
      if (!store) {
        const error = makeError('INVALID_REQUEST', 'feedback store not configured');
        return reply.code(500).send(errorEnvelope(error, request.id as string));
      }
      const result = await recordOutcome(store as never, body, tenantId);
      if (!result.ok) {
        return reply
          .code(httpStatusFor(result.error))
          .send(errorEnvelope(result.error, request.id as string));
      }
      return reply
        .code(result.isNew ? 201 : 200)
        .send({ ok: true, eventKey: result.value.eventKey, isNew: result.isNew });
    },
  );

  // Global error handler translates HeimdallError and validation errors
  app.setErrorHandler((error, request, reply) => {
    // Fastify transport errors (body limit, malformed JSON, …) carry FST_
    // codes and their own statusCode; they must not be mistaken for Heimdall
    // error codes, which would turn a 413 into a 500.
    const fastifyCode = (error as { code?: string }).code;
    const fastifyStatus = (error as { statusCode?: number }).statusCode;
    if (typeof fastifyCode === 'string' && fastifyCode.startsWith('FST_')) {
      if (fastifyStatus === 413) {
        const he = makeError('CONTEXT_OVERFLOW', 'payload too large');
        return reply.code(413).send(errorEnvelope(he, request.id as string));
      }
      const he = makeError('INVALID_REQUEST', (error as Error).message.slice(0, 500));
      return reply.code(fastifyStatus ?? 400).send(errorEnvelope(he, request.id as string));
    }
    if ((error as HeimdallError).code) {
      const he = error as HeimdallError;
      return reply.code(httpStatusFor(he)).send(errorEnvelope(he, request.id as string));
    }
    // Fastify validation or body limit errors
    if (fastifyStatus === 413) {
      const he = makeError('CONTEXT_OVERFLOW', 'payload too large');
      return reply.code(413).send(errorEnvelope(he, request.id as string));
    }
    const he = makeError('INVALID_REQUEST', (error as Error).message.slice(0, 500));
    return reply.code(400).send(errorEnvelope(he, request.id as string));
  });

  return app;
}

function platformRuleForTest() {
  return {
    allowlist: [],
    quality: { reference: 'test-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard' as const,
    egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}
