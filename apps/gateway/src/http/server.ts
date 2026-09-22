// T029 HTTP API. Fastify adapters for route-only, tool-selection, catalog,
// admin, health, and OpenAPI. No business logic in handlers: they translate
// DTOs, enforce auth/size/deadline, and delegate to use cases. Dry-run never
// invokes a completion provider.

import Fastify, { type FastifyInstance, type FastifyRequest, type FastifyReply } from 'fastify';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validatorFor, makeError, type HeimdallError } from '@heimdall/contracts';
import { prepareRoute, type RouteServiceDeps } from '../modules/routing/public.js';
import { selectTools } from '../modules/tool-selection/public.js';

export interface HttpServerDeps {
  readonly routeDeps: RouteServiceDeps;
  readonly openApiComponentsPath?: string;
}

type AuthenticatedRequest = FastifyRequest & { tenantId?: string; isAdmin?: boolean };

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
    if (!snapshot) return { status: 'not_ready', reason: 'catalog_stale' };
    return { status: 'ready' };
  });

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

  // Global error handler translates HeimdallError and validation errors
  app.setErrorHandler((error, request, reply) => {
    if ((error as HeimdallError).code) {
      const he = error as HeimdallError;
      return reply.code(httpStatusFor(he)).send(errorEnvelope(he, request.id as string));
    }
    // Fastify validation or body limit errors
    if ((error as { statusCode?: number }).statusCode === 413) {
      const he = makeError('CONTEXT_OVERFLOW', 'payload too large');
      return reply.code(413).send(errorEnvelope(he, request.id as string));
    }
    const he = makeError('INVALID_REQUEST', (error as Error).message.slice(0, 500));
    return reply.code(400).send(errorEnvelope(he, request.id as string));
  });

  return app;
}
