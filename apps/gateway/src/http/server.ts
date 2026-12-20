// T029 HTTP API. Fastify adapters for route-only, tool-selection, catalog,
// admin, health, and OpenAPI. No business logic in handlers: they translate
// DTOs, enforce auth/size/deadline, and delegate to use cases. Dry-run never
// invokes a completion provider.

import Fastify, { type FastifyInstance, type FastifyRequest, type FastifyReply } from 'fastify';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  validatorFor,
  compareDecimals,
  makeError,
  type ErrorCode,
  type HeimdallError,
  type Money,
  type TenantId,
} from '@heimdall/contracts';
import type {
  CandidateProfile,
  PolicyRule,
  RouteRequest,
  ToolDefinition,
} from '@heimdall/contracts';
import { resolvePolicy } from '../modules/access/public.js';
import {
  boundFor,
  capWithOvershoot,
  hardCapFor,
  outputSchemaFor,
  rankAttempts,
  toolDefinitionsFor,
} from '../modules/invocation/public.js';
import {
  prepareRoute,
  PLATFORM_TENANT,
  verifyTokenSignature,
  verifyPreparedToken,
  requestDigestFor,
  toolDigestFor,
  type RouteServiceDeps,
} from '../modules/routing/public.js';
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
import { registerConsoleAuthRoutes, type ConsoleAuthDeps } from './console-auth.js';
import { registerOperatorRoutes, type OperatorDeps } from './console-operator.js';

type AuthenticatedRequest = FastifyRequest & { tenantId?: TenantId; isAdmin?: boolean };

/**
 * A publication failure that preserves the Heimdall error code.
 *
 * The store returns a result object rather than throwing, so the composition root
 * converts a refusal into this error. Without it the route could only see a bare
 * message and would answer 400 for what is really a conflict or a policy denial —
 * which is how a refused publication ends up looking like a bad request, or worse,
 * like success.
 */
export class PublicationError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = 'PublicationError';
  }
}

/** Helper for the composition root, so the throw site stays a one-liner. */
export function publicationFailure(code: string, message: string): PublicationError {
  return new PublicationError(code, message);
}

/**
 * The coordinator dispatches by candidate ID, while the composition root wires
 * providers by provider name (`openrouter`, `openai`, ...). Map each catalog record
 * to its serving provider: an entry keyed by the candidate ID itself wins (tests
 * inject fakes that way), otherwise the record's provider family. Before this, the
 * deployed gateway passed the name-keyed registry straight through, so every real
 * candidate looked up as "no provider" and no real call could be dispatched.
 */
export function providersByCandidate(
  providers: Record<string, CompletionProvider>,
  records: readonly CandidateProfile[],
): Record<string, CompletionProvider> {
  const out: Record<string, CompletionProvider> = { ...providers };
  for (const record of records) {
    const provider = providers[record.candidateId] ?? providers[record.providerFamily];
    if (provider !== undefined) out[record.candidateId] = provider;
  }
  return out;
}

/**
 * Map a store-level publication failure to the contract's error vocabulary.
 *
 * The store's own codes (`CONFLICT`, `STALE_REVISION`, `POLICY_WIDENING_DENIED`)
 * are not all part of the published `ErrorCode` enum, so they are translated rather
 * than passed through — an unknown code fails schema validation by design, and the
 * envelope must never carry one.
 */
function publicationCode(raw: string): ErrorCode {
  switch (raw) {
    case 'POLICY_DENIED':
    case 'POLICY_WIDENING_DENIED':
      return 'POLICY_DENIED';
    case 'CATALOG_STALE':
      return 'CATALOG_STALE';
    case 'CONFLICT':
    case 'STALE_REVISION':
    case 'IDEMPOTENCY_CONFLICT':
      // An immutable version or a snapshot revision that already exists: the
      // publication clashes with what is stored.
      return 'IDEMPOTENCY_CONFLICT';
    default:
      return 'INVALID_REQUEST';
  }
}

/** HTTP status for a publication failure code. */
function publicationStatus(code: ErrorCode): number {
  if (code === 'IDEMPOTENCY_CONFLICT' || code === 'CATALOG_STALE') return 409;
  if (code === 'POLICY_DENIED') return 422;
  return 400;
}

export interface HttpServerDeps {
  readonly routeDeps: RouteServiceDeps;
  readonly openApiComponentsPath?: string;
  /**
   * Platform publication for the `/v1/admin/*` surface (FE019). When present, a
   * publish request performs the real write and reports its revision. When
   * absent the route refuses instead of returning a false success — an
   * acknowledgement that wrote nothing is exactly the defect R-06/R-07 recorded.
   */
  readonly adminPublication?: {
    publishCatalog(input: {
      records: readonly unknown[];
      snapshotId: string;
      createdAt: string;
    }): Promise<{ snapshotId: string }>;
    publishPolicy(input: {
      tenantId: string;
      version: string;
      rule: unknown;
    }): Promise<{ version: string }>;
  };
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
  /**
   * Console identity surface (FE015). When absent, the identity routes are not
   * registered at all (no half-configured auth).
   */
  readonly identity?: ConsoleAuthDeps;
  /**
   * Durable request-activity projection (FE023). When present, each invocation
   * records one tenant-scoped request row; when absent, nothing is written.
   */
  readonly activityStore?: import('../modules/invocation/public.js').ActivityStore | undefined;
  /**
   * Platform operator surface (FE072). A separate permission domain from the
   * customer console; absent means no operator routes are registered.
   */
  readonly operator?: OperatorDeps | undefined;
  /**
   * Prepared-route token signing secret and TTL (FE026). When present, a
   * `preparedToken` is cryptographically verified and bound to the live request;
   * when absent, prepared-token invocation is refused rather than trusted.
   */
  readonly preparedTokens?:
    | {
        readonly secret: string;
        readonly ttlMs?: number;
      }
    | undefined;
  /**
   * Durable invocation claim store (FE026). When present, idempotency is
   * enforced across replicas and restarts; when absent, an in-process map is used
   * (development only).
   */
  readonly invocationStore?:
    | {
        claimAttempt(inputs: {
          tenantId: string;
          endpoint: string;
          idempotencyKey: string;
          payloadHash: string;
          leaseOwner: string;
          leaseTtlMs: number;
          nowIso: string;
          decisionId?: string;
        }): Promise<
          | { ok: true; value: { status: 'claimed' | 'duplicate'; claimId: number } }
          | { ok: false; error: unknown }
        >;
        /**
         * Committed spend for a tenant, read from the durable activity projection.
         *
         * Without this the invocation path seeds a zeroed ledger per request, so the
         * policy hard cap is enforced per request but never cumulatively: N
         * concurrent requests each see a full budget. Seeding from the durable record
         * is what makes the cap a real ceiling.
         */
        committedSpendMinor?(tenantId: string): Promise<{
          confirmedMinor: string;
          uncertainMinor: string;
          currency: string | null;
        }>;
        /**
         * Budget held by unexpired reservations, in the cap's own currency.
         *
         * Seeding the ledger's `reservedActive` from this is what makes a reservation
         * written by one request visible to a concurrent one.
         */
        heldBudgetMinor?(tenantId: string, currency: string): Promise<string>;
        /**
         * Hold budget for an in-flight attempt, before it is dispatched.
         *
         * `cap` is the enforced ceiling, which is the policy cap plus the documented
         * overspend allowance. A refusal is not an error condition to retry: it means the
         * tenant has no headroom left.
         */
        reserveBudget?(input: {
          tenantId: string;
          amount: { currency: string; amount: string };
          cap: { currency: string; amount: string };
          ttlMs: number;
        }): Promise<{ ok: true; id: number } | { ok: false; code: string; message: string }>;
        /** Release a reservation. Safe to call when the attempt already failed. */
        releaseBudgetReservation?(input: { tenantId: string; id: number }): Promise<void>;
        /** Delete lapsed reservations; the backstop for a holder that died. */
        sweepExpiredReservations?(): Promise<number>;
      }
    | undefined;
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
  // FE011: truthful operation schemas. Each protected operation advertises the
  // API-key security scheme, the request body schema it actually validates, the
  // success schema it actually returns, and the error codes it can produce.
  // Components (including invocationResult/errorEnvelope) come from the single
  // generated schema source, so this reference cannot drift from the contracts.
  const ref = (name: string) => ({ $ref: `#/components/schemas/${name}` });
  const json = (schema: unknown) => ({ 'application/json': { schema } });
  const errorResponse = (description: string) => ({
    description,
    content: json(ref('errorEnvelope')),
  });
  const protectedOp = (spec: Record<string, unknown>) => ({
    security: [{ bearerApiKey: [] }],
    ...spec,
  });
  const openApiSpec = {
    openapi: '3.1.0',
    info: {
      title: 'Heimdall Gateway',
      version: '1.0.0',
      description:
        'Native and OpenAI-compatible gateway API. All /v1 operations require a gateway API key; ' +
        'errors always use the errorEnvelope schema. Streaming responses (Accept: text/event-stream) ' +
        'emit streamEvent payloads as SSE `data:` frames with a terminal frame; aggregated JSON uses ' +
        'invocationResult. Compatibility endpoints support an explicitly documented subset only.',
    },
    servers: [{ url: '/' }],
    components: {
      securitySchemes: {
        bearerApiKey: {
          type: 'http',
          scheme: 'bearer',
          description: 'Gateway API key presented as `Authorization: Bearer <key>` or `x-api-key`.',
        },
      },
      ...((components as { components: Record<string, unknown> })['components'] ?? {}),
    },
    paths: {
      '/v1/routes': {
        post: protectedOp({
          summary: 'Prepare a route (dry-run; never invokes a completion provider)',
          operationId: 'prepareRoute',
          requestBody: { required: true, content: json(ref('routeRequest')) },
          responses: {
            200: { description: 'Prepared route', content: json(ref('routeResult')) },
            400: errorResponse('Malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Key rejected or policy denied'),
            410: errorResponse('Stale prepared route'),
            413: errorResponse('Request body too large'),
            422: errorResponse('No eligible model or insufficient evidence'),
            503: errorResponse('Classifier or catalog unavailable'),
          },
        }),
      },
      '/v1/invocations': {
        post: protectedOp({
          summary: 'Invoke (combined route+invoke, or a prepared route)',
          operationId: 'invoke',
          parameters: [
            {
              name: 'idempotency-key',
              in: 'header',
              required: false,
              schema: { type: 'string', maxLength: 256 },
              description:
                'Duplicate-request key. A repeat with the same payload replays the prior result; a ' +
                'different payload with the same key is a 409 conflict.',
            },
          ],
          requestBody: {
            required: true,
            content: json({
              oneOf: [ref('routeRequest')],
            }),
          },
          responses: {
            200: {
              description:
                'Invocation result. JSON (invocationResult) or SSE (streamEvent frames) depending on Accept.',
              content: {
                'application/json': { schema: ref('invocationResult') },
                'text/event-stream': { schema: { type: 'string' } },
              },
            },
            400: errorResponse('Malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Key rejected or policy denied'),
            409: errorResponse('Idempotency conflict'),
            410: errorResponse('Stale prepared route'),
            413: errorResponse('Request body too large'),
            422: errorResponse('No eligible model or insufficient evidence'),
            429: errorResponse('Budget exceeded'),
            499: errorResponse('Cancelled'),
            502: errorResponse('Provider failure'),
            503: errorResponse('Classifier or catalog unavailable'),
            504: errorResponse('Deadline exceeded'),
          },
        }),
      },
      '/v1/outcomes': {
        post: protectedOp({
          summary: 'Record caller-reported outcome feedback',
          operationId: 'recordOutcome',
          responses: {
            201: { description: 'New outcome recorded', content: json({ type: 'object' }) },
            200: {
              description: 'Duplicate outcome (idempotent)',
              content: json({ type: 'object' }),
            },
            400: errorResponse('Malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Key rejected'),
          },
        }),
      },
      '/v1/chat/completions': {
        post: protectedOp({
          summary: 'OpenAI-compatible chat completions (documented subset only)',
          operationId: 'chatCompletions',
          responses: {
            200: {
              description: 'Chat completion or SSE chunks',
              content: json({ type: 'object' }),
            },
            400: errorResponse('Unsupported option or malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Key rejected or policy denied'),
            409: errorResponse('Idempotency conflict'),
            422: errorResponse('No eligible model'),
            429: errorResponse('Budget exceeded'),
            499: errorResponse('Cancelled'),
            502: errorResponse('Provider failure'),
          },
        }),
      },
      '/v1/responses': {
        post: protectedOp({
          summary: 'OpenAI-compatible responses (documented subset only)',
          operationId: 'createResponse',
          responses: {
            200: { description: 'Response or SSE events', content: json({ type: 'object' }) },
            400: errorResponse('Unsupported option or malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Key rejected or policy denied'),
            409: errorResponse('Idempotency conflict'),
            422: errorResponse('No eligible model'),
            429: errorResponse('Budget exceeded'),
            499: errorResponse('Cancelled'),
            502: errorResponse('Provider failure'),
          },
        }),
      },
      '/v1/tools/select': {
        post: protectedOp({
          summary:
            'Select tools from a caller-supplied catalog (selection only; never executes tools)',
          operationId: 'selectTools',
          responses: {
            200: {
              description: 'Selected and omitted tools with a schema digest',
              content: json({
                type: 'object',
                properties: {
                  selected: { type: 'array', items: ref('toolDefinition') },
                  omitted: {
                    type: 'array',
                    items: {
                      type: 'object',
                      properties: {
                        id: ref('toolId'),
                        reason: { type: 'string', maxLength: 256 },
                      },
                      required: ['id', 'reason'],
                    },
                  },
                  schemaDigest: { type: 'string', maxLength: 128 },
                },
                required: ['selected', 'omitted', 'schemaDigest'],
              }),
            },
            400: errorResponse('Malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Key rejected'),
            422: errorResponse('Essential tools do not fit the budget'),
          },
        }),
      },
      '/v1/models': {
        get: protectedOp({
          summary: 'List models visible to the authenticated tenant under its effective policy',
          operationId: 'listModels',
          parameters: [
            {
              name: 'cursor',
              in: 'query',
              required: false,
              schema: { type: 'string', maxLength: 512 },
            },
            {
              name: 'limit',
              in: 'query',
              required: false,
              schema: { type: 'integer', minimum: 1, maximum: 100, default: 50 },
            },
          ],
          responses: {
            200: {
              description: 'Tenant-scoped model projection',
              content: json({
                type: 'object',
                properties: {
                  tenant: ref('tenantId'),
                  revision: ref('revisionId'),
                  records: { type: 'array', items: ref('candidateProfile') },
                  nextCursor: { type: ['string', 'null'], maxLength: 512 },
                  total: { type: 'integer', minimum: 0 },
                },
                required: ['tenant', 'revision', 'records'],
              }),
            },
            401: errorResponse('Missing API key'),
            403: errorResponse('Key rejected'),
            503: errorResponse('No active catalog'),
          },
        }),
      },
      '/v1/admin/catalog/publish': {
        post: protectedOp({
          summary: 'Publish a staged catalog snapshot (platform administrator only)',
          operationId: 'publishCatalog',
          responses: {
            200: { description: 'Published snapshot', content: json({ type: 'object' }) },
            400: errorResponse('Malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Administrator authority required'),
            409: errorResponse('Conflicting revision'),
          },
        }),
      },
      '/v1/admin/policies/publish': {
        post: protectedOp({
          summary: 'Publish an immutable policy version (platform administrator only)',
          operationId: 'publishPolicy',
          responses: {
            200: { description: 'Published policy version', content: json({ type: 'object' }) },
            400: errorResponse('Malformed request'),
            401: errorResponse('Missing API key'),
            403: errorResponse('Administrator authority required'),
            409: errorResponse('Duplicate or conflicting version'),
          },
        }),
      },
      '/health/live': {
        get: {
          summary: 'Process liveness',
          operationId: 'healthLive',
          security: [],
          responses: { 200: { description: 'Live', content: json({ type: 'object' }) } },
        },
      },
      '/health/ready': {
        get: {
          summary: 'Readiness (catalog/policy availability only; not provider readiness)',
          operationId: 'healthReady',
          security: [],
          responses: {
            200: { description: 'Readiness snapshot', content: json({ type: 'object' }) },
          },
        },
      },
    },
  } as const;
  app.get('/openapi.json', async (_request, _reply) => openApiSpec);
  app.get('/v1/openapi.json', async (_request, _reply) => openApiSpec);

  // Console identity surface (FE015). Registered only when configured.
  if (deps.identity) {
    registerConsoleAuthRoutes(app, deps.identity);
  }
  // Platform operator surface (FE072). A separate permission domain.
  if (deps.operator) {
    registerOperatorRoutes(app, deps.operator);
  }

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

  // GET /v1/models — tenant-scoped, policy-filtered, paginated projection.
  // FE011/FE020: never return another tenant's candidates, fixture-only
  // records in production, or candidates the effective policy denies.
  app.get(
    '/v1/models',
    { preHandler: authenticate },
    async (request: AuthenticatedRequest, reply) => {
      const snapshot = await deps.routeDeps.stores.getActiveSnapshot();
      if (!snapshot) {
        const error = makeError('CATALOG_STALE', 'no active catalog');
        return reply.code(503).send(errorEnvelope(error, request.id as string));
      }
      const tenantId = request.tenantId as TenantId;
      const platformVersion = await deps.routeDeps.stores.latestPolicyVersion(
        PLATFORM_TENANT as TenantId,
      );
      if (!platformVersion) {
        const error = makeError('INVALID_REQUEST', 'platform policy is not published');
        return reply.code(httpStatusFor(error)).send(errorEnvelope(error, request.id as string));
      }
      const platformRule = await deps.routeDeps.stores.getPolicy(
        PLATFORM_TENANT as TenantId,
        platformVersion as never,
      );
      if (!platformRule) {
        const error = makeError('INVALID_REQUEST', 'platform policy is not published');
        return reply.code(httpStatusFor(error)).send(errorEnvelope(error, request.id as string));
      }
      // The tenant override narrows the platform baseline. A tenant without a
      // published policy sees the platform baseline, never another tenant's rule.
      const tenantVersion = await deps.routeDeps.stores
        .latestPolicyVersion(tenantId)
        .catch(() => null);
      const tenantRule = tenantVersion
        ? await deps.routeDeps.stores.getPolicy(tenantId, tenantVersion as never)
        : null;
      const allowlist = tenantRule?.allowlist ?? platformRule.allowlist;
      const denied = tenantRule?.deniedCandidates ?? platformRule.deniedCandidates ?? [];
      const admitted = (candidateId: string): boolean => {
        if (denied.includes(candidateId as never)) return false;
        return allowlist.length === 0 || allowlist.includes(candidateId as never);
      };
      const query = (request.query ?? {}) as { cursor?: unknown; limit?: unknown };
      const rawLimit =
        typeof query.limit === 'string' ? Number.parseInt(query.limit, 10) : query.limit;
      const limit = Number.isFinite(rawLimit)
        ? Math.min(100, Math.max(1, Math.floor(rawLimit as number)))
        : 50;
      const cursor = typeof query.cursor === 'string' ? query.cursor : undefined;

      const visible = snapshot.records
        .filter((record) => deps.routeDeps.allowFixture || !record.fixture)
        .filter((record) => admitted(record.candidateId))
        .slice()
        .sort((a, b) =>
          a.candidateId < b.candidateId ? -1 : a.candidateId > b.candidateId ? 1 : 0,
        );
      const start = cursor === undefined ? 0 : visible.findIndex((r) => r.candidateId > cursor);
      const page = start === -1 ? [] : visible.slice(start, start + limit);
      const last = page[page.length - 1];
      const hasMore = start !== -1 && start + limit < visible.length;
      return reply.code(200).send({
        tenant: tenantId,
        revision: snapshot.revision,
        records: page,
        nextCursor: hasMore && last ? last.candidateId : null,
        total: visible.length,
      });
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
      // A real write, not an acknowledgement. Without the publication dependency
      // the route refuses rather than claiming a snapshot was published.
      if (!deps.adminPublication) {
        const error = makeError(
          'INVALID_REQUEST',
          'catalog publication is not configured on this gateway',
        );
        return reply.code(503).send(errorEnvelope(error, request.id as string));
      }
      try {
        const published = await deps.adminPublication.publishCatalog({
          records: body.records,
          snapshotId: body.snapshotId,
          createdAt: body.createdAt,
        });
        return reply.code(200).send({ ok: true, snapshotId: published.snapshotId });
      } catch (cause) {
        // A coded failure keeps its code and status; anything else is genuinely a
        // bad request.
        const code = publicationCode(
          cause instanceof PublicationError ? cause.code : 'INVALID_REQUEST',
        );
        const error = makeError(
          code,
          cause instanceof Error ? cause.message : 'catalog publication failed',
        );
        return reply.code(publicationStatus(code)).send(errorEnvelope(error, request.id as string));
      }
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
      // A real immutable write, not an acknowledgement (R-07).
      if (!deps.adminPublication) {
        const error = makeError(
          'INVALID_REQUEST',
          'policy publication is not configured on this gateway',
        );
        return reply.code(503).send(errorEnvelope(error, request.id as string));
      }
      try {
        const published = await deps.adminPublication.publishPolicy({
          tenantId: body.tenantId,
          version: body.version,
          rule: body.rule,
        });
        return reply.code(200).send({ ok: true, version: published.version });
      } catch (cause) {
        const code = publicationCode(
          cause instanceof PublicationError ? cause.code : 'INVALID_REQUEST',
        );
        const error = makeError(
          code,
          cause instanceof Error ? cause.message : 'policy publication failed',
        );
        return reply.code(publicationStatus(code)).send(errorEnvelope(error, request.id as string));
      }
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
      body: {
        status: 'completed' as const,
        candidateId: result.candidateId,
        events: result.events,
        ...(result.usage === undefined ? {} : { usage: result.usage }),
        attemptsUsed: result.attemptsUsed,
      },
    }),
    failedJson: (error, requestId) => ({
      status: httpStatusFor(error),
      body: errorEnvelope(error, requestId),
    }),
    interruptedJson: (result) => ({
      status: 200,
      body: {
        status: 'interrupted' as const,
        candidateId: result.candidateId,
        events: result.events,
        ...(result.usage === undefined ? {} : { usage: result.usage }),
        attemptsUsed: result.attemptsUsed,
      },
    }),
    eventFrames: (event) => [`data: ${JSON.stringify(event)}\n\n`],
    failedFrame: (error) => `event: error\ndata: ${JSON.stringify({ error })}\n\n`,
    interruptedFrames: (events, reason) => [
      ...events.map((event) => `data: ${JSON.stringify(event)}\n\n`),
      `event: interrupted\ndata: ${JSON.stringify({ interrupted: true, reason })}\n\n`,
    ],
    completedCacheBody: (result) => ({
      status: 'completed',
      candidateId: result.candidateId,
      events: result.events,
      ...(result.usage === undefined ? {} : { usage: result.usage }),
      attemptsUsed: result.attemptsUsed,
    }),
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

  /**
   * Build coordinator inputs from the real prepared decision (FE026). The
   * selected record, the effective policy, the request's own tool definitions
   * and the policy hard cap are the actual inputs; nothing is synthesised.
   */
  /**
   * Durable spend this tenant has already committed, in the cap's own terms.
   *
   * Read once per invocation and passed into the ledger so the hard cap is a real
   * cumulative ceiling rather than a per-request one. A read failure degrades to
   * "unknown" (no seeding) rather than to "zero", because pretending the tenant has
   * spent nothing would silently widen the cap — the same class of false-success
   * this path has produced before.
   */
  async function committedSpend(
    tenantId: string,
  ): Promise<{ confirmedMinor: string; uncertainMinor: string } | null> {
    const read = deps.invocationStore?.committedSpendMinor;
    if (read === undefined) return null;
    try {
      const totals = await read.call(deps.invocationStore, tenantId);
      return { confirmedMinor: totals.confirmedMinor, uncertainMinor: totals.uncertainMinor };
    } catch {
      return null;
    }
  }

  /**
   * How long a reservation may be held before it stops counting toward the cap.
   *
   * Long enough to cover a slow provider call; short enough that a reservation leaked by a
   * killed process cannot consume budget for a working day. It is a backstop, not the
   * primary release — every normal path releases in a `finally`.
   */
  const RESERVATION_TTL_MS = 10 * 60 * 1000;

  /** Budget the tenant already holds through unexpired reservations, in the cap's currency. */
  async function heldBudget(tenantId: string, currency: string): Promise<string | null> {
    const read = deps.invocationStore?.heldBudgetMinor;
    if (read === undefined) return null;
    try {
      return await read.call(deps.invocationStore, tenantId, currency);
    } catch {
      return null;
    }
  }

  /**
   * Hold budget for an in-flight attempt before it is dispatched.
   *
   * A refusal is `BUDGET_EXCEEDED` — the request is over the ceiling, not the guard
   * broken. An unexpected failure also refuses, because the alternative is admitting spend
   * while the thing that enforces the cap is unavailable, and a budget guard that fails
   * open is not a guard. A store that does not implement reservations is skipped, which is
   * the pre-existing behaviour rather than a new refusal.
   */
  async function reserveAttemptBudget(
    tenantId: string,
    built: {
      reservationBoundMinor?: string | undefined;
      enforcedCapMinor?: string | undefined;
      ledger: { hardCap: { currency: string; amount: string } };
    },
  ): Promise<{ id: number | null; error?: HeimdallError }> {
    const reserve = deps.invocationStore?.reserveBudget;
    const bound = built.reservationBoundMinor;
    if (reserve === undefined || bound === undefined || bound === '0') return { id: null };
    const currency = built.ledger.hardCap.currency;
    const cap = { currency, amount: built.enforcedCapMinor ?? built.ledger.hardCap.amount };
    try {
      const held = await reserve.call(deps.invocationStore, {
        tenantId,
        amount: { currency, amount: bound },
        cap,
        ttlMs: RESERVATION_TTL_MS,
      });
      return held.ok
        ? { id: held.id }
        : { id: null, error: makeError(held.code as ErrorCode, held.message) };
    } catch (error) {
      return {
        id: null,
        error: makeError(
          'PROVIDER_UNAVAILABLE',
          `budget reservation could not be held: ${String((error as Error).message ?? error)}`,
        ),
      };
    }
  }

  /** Release a held reservation. Never throws: a failed release lapses on its own lease. */
  async function releaseAttemptBudget(tenantId: string, id: number | null): Promise<void> {
    if (id === null) return;
    const release = deps.invocationStore?.releaseBudgetReservation;
    if (release === undefined) return;
    try {
      await release.call(deps.invocationStore, { tenantId, id });
    } catch {
      // The lease is the backstop; nothing here should fail an already-finished request.
    }
  }

  /**
   * A decimal amount scaled by the overspend allowance (1.2), exactly.
   *
   * Imported from `price-bound.ts`, beside the rest of the money arithmetic, so it can be
   * tested directly rather than living privately in this file.
   */

  function buildInvokeArgs(params: {
    candidateId: string;
    selectedTools: string[];
    routeRequest: RouteRequestLike | undefined;
    abortSignal: AbortSignal;
    deadlineAtMs: number;
    attemptId: never;
    providers: Record<string, CompletionProvider>;
    snapshot: { revision: string; records: CandidateProfile[] };
    policy: PolicyRule;
    fallbackCandidateIds: string[];
    estimateInputTokens: (text: string) => number;
    /** Durable spend already committed by this tenant, in the cap's currency. */
    committedConfirmedMinor?: string | undefined;
    committedUncertainMinor?: string | undefined;
    /** Budget the tenant is already holding through unexpired reservations. */
    heldReservedMinor?: string | undefined;
  }):
    | (Parameters<typeof invokeRoute>[0] & {
        /** Worst-case cost across priced records; the amount to hold before dispatch. */
        reservationBoundMinor?: string | undefined;
        /** The policy cap plus the overspend allowance, as the enforced ceiling. */
        enforcedCapMinor?: string | undefined;
      })
    | { readonly error: HeimdallError } {
    const record = params.snapshot.records.find((r) => r.candidateId === params.candidateId);
    if (!record) {
      return {
        error: makeError(
          'CATALOG_STALE',
          `selected candidate ${params.candidateId} is not in the active snapshot`,
        ),
      };
    }
    const request = params.routeRequest as RouteRequest | undefined;
    if (request === undefined) {
      return { error: makeError('INVALID_REQUEST', 'routeRequest is required for invocation') };
    }
    const tools = toolDefinitionsFor(request, params.selectedTools);
    if (!tools.ok) return { error: tools.error };
    const hardCap = hardCapFor(params.policy);
    if (hardCap === undefined) {
      // Strict-cap mode is refused without an enforceable bound rather than
      // inventing one.
      return { error: makeError('INVALID_REQUEST', 'policy has no hard budget cap') };
    }
    const recordsById = new Map(params.snapshot.records.map((r) => [r.candidateId, r]));
    const needs = {
      inputTokens: params.estimateInputTokens(JSON.stringify(request.messages)),
      toolSchemaTokens: params.selectedTools.reduce(
        (sum, id) => sum + deps.routeDeps.estimateToolTokens({ id } as never),
        0,
      ),
      outputReserveTokens: request.contextRequirements?.requiredOutputTokens ?? 2000,
    };
    /*
     * How much to hold before dispatching.
     *
     * The bound is per candidate, and the coordinator picks the candidate, so a request
     * cannot know its own cost in advance. It can know the worst case: the largest bound
     * across every priced record in the snapshot. That over-reserves whenever a cheaper
     * candidate is chosen, which is the safe direction — the alternative under-reserves
     * and admits work the cap cannot cover. Unpriced records contribute nothing, matching
     * the coordinator, which skips them.
     */
    const bounds = params.snapshot.records
      .map((record) => boundFor(record, needs))
      .filter(
        (bound): bound is Money => bound !== undefined && bound.currency === hardCap.currency,
      );
    const reservationBoundMinor =
      bounds.length === 0
        ? undefined
        : bounds
            .map((bound) => bound.amount)
            .reduce(
              (max, amount) => ((compareDecimals(amount, max) ?? -1) > 0 ? amount : max),
              '0',
            );
    /*
     * The enforced ceiling is the policy cap plus the overspend allowance.
     *
     * A reservation is an upper bound and the settled cost is usually lower, so enforcing
     * exactly the cap would refuse a tenant who still has real headroom — the allowance is
     * what stops the guard from being tighter than the policy it enforces. It is applied
     * wherever the cap is compared, so the in-memory ledger and the durable reservation
     * agree; a cap enforced two different ways is worse than either.
     */
    const enforcedCap = {
      currency: hardCap.currency,
      amount: capWithOvershoot(hardCap.amount),
    };
    // Seed the ledger with spend the tenant has already committed and with budget already
    // held by in-flight reservations. A zeroed ledger per request would enforce the cap
    // only within one request, letting N concurrent requests each spend the full budget.
    const ledger = {
      hardCap: enforcedCap,
      reservedActive: {
        currency: enforcedCap.currency,
        amount: params.heldReservedMinor ?? '0',
      },
      confirmedTotal: {
        currency: enforcedCap.currency,
        amount: params.committedConfirmedMinor ?? '0',
      },
      uncertainTotal: {
        currency: enforcedCap.currency,
        amount: params.committedUncertainMinor ?? '0',
      },
    };
    const ranked = rankAttempts({
      record,
      policy: params.policy,
      request,
      selectedToolIds: params.selectedTools,
      fallbackCandidateIds: params.fallbackCandidateIds,
      recordsById,
      ledger,
      attemptCostBound: () => undefined,
    } as never);
    return {
      ranked,
      policy: params.policy,
      tools: tools.tools,
      messages: request.messages,
      tokenNeeds: {
        inputTokens: needs.inputTokens,
        toolSchemaTokens: needs.toolSchemaTokens,
        requiredOutputTokens: needs.outputReserveTokens,
      },
      ledger,
      reservationBoundMinor,
      enforcedCapMinor: enforcedCap.amount,
      // Real admission bound from the record's price schedule; an unpriced
      // candidate yields undefined and the coordinator skips it.
      attemptCostBound: (id: string) => boundFor(recordsById.get(id), needs),
      providers: providersByCandidate(params.providers, params.snapshot.records),
      maxAttempts: 3,
      maxSameModelRetries: 1,
      mode: 'internal',
      deadlineAtMs: params.deadlineAtMs,
      now: () => Date.now(),
      signal: params.abortSignal,
      attemptId: params.attemptId,
      ...(outputSchemaFor(request) === undefined
        ? {}
        : { outputSchema: outputSchemaFor(request) as object }),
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
      const startedAtMs = Date.now();
      const keyPublicId =
        (request as AuthenticatedRequest & { keyPublicId?: string }).keyPublicId ?? null;
      const activityStore = deps.activityStore;
      const activityRequestId =
        deps.activityStore === undefined
          ? undefined
          : `req_${randomUUID().replace(/-/g, '').slice(0, 20)}`;

      /** Persist the request outcome (FE023). Never blocks the response. */
      const recordActivity = async (
        status: 'completed' | 'interrupted' | 'failed',
        result: { candidateId?: unknown; events?: unknown } | undefined,
        reason?: string,
      ): Promise<void> => {
        if (activityStore === undefined || activityRequestId === undefined) return;
        const actualCandidateId =
          result !== undefined && typeof result.candidateId === 'string'
            ? result.candidateId
            : undefined;
        try {
          await activityStore.finishRequest(activityRequestId, tenantId, {
            status,
            ...(prepared === undefined ? {} : { selectedCandidateId: prepared.candidateId }),
            ...(actualCandidateId === undefined ? {} : { actualCandidateId }),
            selectedToolIds: selectedTools,
            durationMs: Date.now() - startedAtMs,
            ...(reason === undefined ? {} : { reasonCodes: [reason] }),
            ...(routeRequest !== undefined && typeof routeRequest === 'object'
              ? { policyVersion: (routeRequest as { policyRef?: string }).policyRef ?? null }
              : {}),
          });
        } catch {
          // Activity is a read model; a write failure never changes the response.
        }
      };

      const beginActivity = async (): Promise<void> => {
        if (activityStore === undefined || activityRequestId === undefined) return;
        try {
          await activityStore.beginRequest({
            requestId: activityRequestId,
            workspaceId: tenantId,
            applicationId: null,
            keyPublicId,
          });
        } catch {
          // ignore
        }
      };

      // Idempotency: same key + same payload hash returns prior result without second provider call.
      const payloadHash = digestCanonical(body ?? {});
      const prior = idempotencyMemory.get(key) as
        | { hash: string; status: number; body: unknown; headers: Record<string, string> }
        | undefined;
      // Durable cross-replica conflict detection (FE026): when the claim store is
      // wired, a conflicting payload is refused before any provider work, and a
      // duplicate claim is recorded. A repeat inside the same process still
      // replays the cached response below.
      if (deps.invocationStore !== undefined && prior === undefined) {
        const claim = await deps.invocationStore.claimAttempt({
          tenantId,
          endpoint: responder.namespace,
          idempotencyKey,
          payloadHash,
          leaseOwner: `${process.pid}`,
          leaseTtlMs: 60_000,
          nowIso: new Date().toISOString(),
        });
        if (!claim.ok) {
          const error = makeError('IDEMPOTENCY_CONFLICT', 'same key with different payload');
          return reply.code(409).send(errorEnvelope(error, request.id as string));
        }
      }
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
      // Declared here so both the prepared-token branch and route preparation
      // can set the selected candidate.
      let candidateId = '';
      let prepared: { candidateId: string; selectedToolIds: string[] } | undefined;
      let preparedPayload:
        | { cid: string; pd: string; cr: string; exp: number; did: string }
        | undefined;
      if (typeof body?.preparedToken === 'string') {
        // Prepared-route verification (FE026). Without a configured secret the
        // gateway refuses rather than trusting a shape check. With one, the
        // token's signature, expiry and tenant binding are verified before any
        // provider work; digests are re-checked against the live request once it
        // has been understood.
        if (deps.preparedTokens === undefined) {
          const error = makeError('STALE_PREPARED_ROUTE', 'prepared tokens are not configured');
          const mapped = responder.routeErrorJson(error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
        const signed = verifyTokenSignature({
          token: body.preparedToken,
          secret: deps.preparedTokens.secret,
          nowMs: Date.now(),
          expectedTenantId: tenantId as TenantId,
        });
        if (!signed.ok) {
          const mapped = responder.routeErrorJson(signed.error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
        preparedPayload = {
          cid: signed.payload.cid,
          pd: signed.payload.pd,
          cr: signed.payload.cr,
          exp: signed.payload.exp,
          did: signed.payload.did,
        };
        candidateId = signed.payload.cid;
        prepared = { candidateId: signed.payload.cid, selectedToolIds: [] };
      }
      if (routeRequest !== undefined && !validatorFor('routeRequest')(routeRequest)) {
        const error = makeError('INVALID_REQUEST', 'routeRequest fails validation');
        const mapped = responder.routeErrorJson(error, request.id as string);
        return reply.code(mapped.status).send(mapped.body);
      }

      // For dry-run vs invoke distinction: this endpoint always invokes. But we need route info first.
      let invokeViaRoute: Awaited<ReturnType<typeof prepareRoute>> | undefined;
      let selectedTools: string[] = [];
      let fallbackCandidateIds: string[] = [];
      let routeSnapshot: { revision: string; records: CandidateProfile[] } | undefined;
      let effectivePolicy: PolicyRule | undefined;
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
        fallbackCandidateIds = prep.route.rankedFallbacks;
        prepared = { candidateId, selectedToolIds: selectedTools };

        // Resolve the real snapshot and effective policy the decision was made
        // against. A missing snapshot or policy is a refusal, never a synthetic
        // default (FE026).
        const requestLike = routeRequest as RouteRequestLike;
        const snapshot = await deps.routeDeps.stores.getActiveSnapshot();
        if (!snapshot) {
          const error = makeError('CATALOG_STALE', 'no active catalog snapshot');
          const mapped = responder.routeErrorJson(error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
        const platformVersion = await deps.routeDeps.stores.latestPolicyVersion(
          PLATFORM_TENANT as TenantId,
        );
        const platformRule = platformVersion
          ? await deps.routeDeps.stores.getPolicy(PLATFORM_TENANT as TenantId, platformVersion)
          : null;
        const tenantRule = await deps.routeDeps.stores.getPolicy(
          tenantId as TenantId,
          requestLike.policyRef as never,
        );
        if (!platformVersion || !platformRule || !tenantRule) {
          const error = makeError('POLICY_DENIED', 'effective policy could not be resolved');
          const mapped = responder.routeErrorJson(error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
        const resolved = resolvePolicy({
          platform: platformRule,
          platformVersion,
          tenant: { version: requestLike.policyRef as never, override: tenantRule },
          authenticatedTenant: tenantId as TenantId,
        });
        if (!resolved.ok) {
          const mapped = responder.routeErrorJson(resolved.error, request.id as string);
          return reply.code(mapped.status).send(mapped.body);
        }
        effectivePolicy = resolved.effective.rule;
        routeSnapshot = { revision: snapshot.revision, records: snapshot.records };

        // Prepared-token binding re-check (FE026): once the live request is
        // understood, the token must still match its candidate, policy version,
        // catalog revision and the prepared decision it names.
        if (preparedPayload !== undefined) {
          const bound = verifyPreparedToken({
            token: body.preparedToken as string,
            secret: deps.preparedTokens?.secret as string,
            nowMs: Date.now(),
            expectedTenantId: tenantId as TenantId,
            liveRequestDigest: requestDigestFor(requestLike.messages),
            liveToolDigest: toolDigestFor(prep.route.selectedToolIds),
            livePolicyVersion: requestLike.policyRef as never,
            liveCatalogRevision: snapshot.revision,
            liveCandidateId: prep.route.candidateId as never,
          });
          if (!bound.ok) {
            const mapped = responder.routeErrorJson(bound.error, request.id as string);
            return reply.code(mapped.status).send(mapped.body);
          }
        }
      }

      // Build coordinator inputs. Use fake/providers from deps if provided, else no providers (will fail gracefully).
      const providers = deps.providers ?? {};
      const estimateInputTokens = (text: string): number => deps.routeDeps.estimateTokens(text);
      const doStream =
        body?.stream !== false &&
        (request.headers['accept'] as string | undefined)?.includes('text/event-stream') !== false;

      // Total deadline: from body or default 30s, bounded.
      const deadlineMs = 30000;
      const deadlineAtMs = Date.now() + deadlineMs;
      await beginActivity();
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
          const committed = await committedSpend(request.tenantId as string);
          const capCurrency =
            effectivePolicy === undefined ? undefined : hardCapFor(effectivePolicy)?.currency;
          const held =
            capCurrency === undefined
              ? null
              : await heldBudget(request.tenantId as string, capCurrency);
          const built = buildInvokeArgs({
            candidateId,
            selectedTools,
            routeRequest: routeRequest as RouteRequestLike | undefined,
            abortSignal: abortController.signal,
            deadlineAtMs,
            attemptId,
            providers,
            ...(routeSnapshot === undefined ? {} : { snapshot: routeSnapshot }),
            ...(effectivePolicy === undefined ? {} : { policy: effectivePolicy }),
            fallbackCandidateIds,
            estimateInputTokens,
            ...(committed === null
              ? {}
              : {
                  committedConfirmedMinor: committed.confirmedMinor,
                  committedUncertainMinor: committed.uncertainMinor,
                }),
            ...(held === null ? {} : { heldReservedMinor: held }),
          } as never);
          if ('error' in built) {
            const mapped = responder.failedJson(built.error, request.id as string);
            return reply.code(mapped.status).send(mapped.body);
          }
          const reservation = await reserveAttemptBudget(request.tenantId as string, built);
          if (reservation.error !== undefined) {
            const mapped = responder.failedJson(reservation.error, request.id as string);
            return reply.code(mapped.status).send(mapped.body);
          }
          let result: Awaited<ReturnType<typeof invokeRoute>>;
          try {
            result = await invokeRoute(built);
          } finally {
            // Released on every path, including a throw: a reservation that outlives its
            // attempt is budget the tenant cannot spend.
            await releaseAttemptBudget(request.tenantId as string, reservation.id);
          }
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
          const activityCandidate =
            result.status === 'failed' || result.status === 'recover'
              ? undefined
              : { candidateId: result.candidateId };
          await recordActivity(
            result.status === 'completed' ? 'completed' : 'interrupted',
            activityCandidate,
            result.status === 'interrupted' ? result.reason : undefined,
          );
          request.raw.off('close', onClose);
          return reply.code(mapped.status).send(mapped.body);
        } catch (error) {
          const he = (error as HeimdallError).code
            ? (error as HeimdallError)
            : makeError('PROVIDER_PROTOCOL_ERROR', 'invoke failed');
          const mapped = responder.failedJson(he, request.id as string);
          await recordActivity('failed', undefined, he.code);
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
        const committed = await committedSpend(request.tenantId as string);
        const capCurrency =
          effectivePolicy === undefined ? undefined : hardCapFor(effectivePolicy)?.currency;
        const held =
          capCurrency === undefined
            ? null
            : await heldBudget(request.tenantId as string, capCurrency);
        const built = buildInvokeArgs({
          candidateId,
          selectedTools,
          routeRequest: routeRequest as RouteRequestLike | undefined,
          abortSignal: abortController.signal,
          deadlineAtMs,
          attemptId,
          providers,
          ...(routeSnapshot === undefined ? {} : { snapshot: routeSnapshot }),
          ...(effectivePolicy === undefined ? {} : { policy: effectivePolicy }),
          fallbackCandidateIds,
          estimateInputTokens,
          ...(committed === null
            ? {}
            : {
                committedConfirmedMinor: committed.confirmedMinor,
                committedUncertainMinor: committed.uncertainMinor,
              }),
          ...(held === null ? {} : { heldReservedMinor: held }),
        } as never);
        if ('error' in built) {
          await writeWithBackpressure(responder.failedFrame(built.error));
          return;
        }
        const reservation = await reserveAttemptBudget(request.tenantId as string, built);
        if (reservation.error !== undefined) {
          await writeWithBackpressure(responder.failedFrame(reservation.error));
          return;
        }
        let result: Awaited<ReturnType<typeof invokeRoute>>;
        try {
          result = await invokeRoute(built);
        } finally {
          // Released before the frames are written: the attempt has finished, so the
          // budget is no longer in flight even though the response is still streaming.
          await releaseAttemptBudget(request.tenantId as string, reservation.id);
        }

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

/** The subset of a route request the invocation path reads. */
type RouteRequestLike = Pick<RouteRequest, 'messages' | 'policyRef'> & {
  outputSchema?: unknown;
  contextRequirements?: { requiredOutputTokens?: number };
  toolSelection?: { catalog?: ToolDefinition[] };
};
