// Platform operator HTTP surface (FE072). This is a SEPARATE permission domain
// from the customer console: operator authority comes from configured account
// ids and never from a workspace role or an email match. Every route requires a
// verified session AND operator authority, and every mutation is audited by the
// owning service. No route accepts a client-selected scope to bypass a rule.
import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import {
  SESSION_COOKIE,
  type IdentityService,
  type SessionView,
} from '../modules/identity/public.js';
import type { AdmissionService } from '../modules/admission/public.js';
import type { FlagRegistry } from '../modules/flags/public.js';
import type { TestBudgetService } from '../modules/testing/public.js';
import type { ConnectionService } from '../modules/connections/public.js';
import type { SupportService } from '../modules/support/public.js';
import type { MetricsRegistry } from '../platform/metrics.js';

export interface OperatorDeps {
  readonly identity: IdentityService;
  readonly admission: AdmissionService;
  readonly flags: FlagRegistry;
  readonly budget: TestBudgetService;
  readonly connections?: ConnectionService | undefined;
  readonly support?: SupportService | undefined;
  /**
   * Real platform counts for the overview. Absent means the overview omits the
   * section entirely rather than showing a placeholder.
   */
  readonly stats?:
    | {
        counts(): Promise<{
          accounts: number;
          workspaces: number;
          applications: number;
          activeKeys: number;
          requests24h: number;
        }>;
      }
    | undefined;
  /** Operator account ids from configuration; the only source of authority. */
  readonly isOperator: (accountId: string) => Promise<boolean> | boolean;
  readonly metrics?: MetricsRegistry | undefined;
}

function readCookie(request: FastifyRequest, name: string): string | undefined {
  const header = request.headers['cookie'];
  if (typeof header !== 'string') return undefined;
  for (const part of header.split(';')) {
    const [key, ...rest] = part.trim().split('=');
    if (key === name) return rest.join('=');
  }
  return undefined;
}

function errorBody(code: string, message: string, requestId: string): unknown {
  return { error: { code, message, requestId, retryable: false } };
}

export function registerOperatorRoutes(app: FastifyInstance, deps: OperatorDeps): void {
  async function requireOperator(
    request: FastifyRequest,
    reply: FastifyReply,
  ): Promise<SessionView | undefined> {
    const token = readCookie(request, SESSION_COOKIE);
    const verified = await deps.identity.verifySession(token);
    if (!verified.ok) {
      reply
        .code(verified.error.code === 'FORBIDDEN' ? 403 : 401)
        .send(errorBody(verified.error.code, verified.error.message, request.id));
      return undefined;
    }
    if (!(await deps.isOperator(verified.value.accountId))) {
      // A workspace owner is not a platform operator.
      reply
        .code(403)
        .send(errorBody('FORBIDDEN', 'platform operator authority is required', request.id));
      return undefined;
    }
    return verified.value;
  }

  function requireCsrf(request: FastifyRequest, reply: FastifyReply, expected: string): boolean {
    const presented = request.headers['x-csrf-token'];
    if (typeof presented !== 'string' || presented !== expected) {
      reply.code(403).send(errorBody('FORBIDDEN', 'missing or invalid CSRF token', request.id));
      return false;
    }
    return true;
  }

  // --- Overview (FE072) ----------------------------------------------------

  app.get('/console/v1/operator/overview', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    const [budget, admission, counts] = await Promise.all([
      deps.budget.status(),
      deps.admission.getConfig(operator.accountId),
      // Real platform counts. A failure here degrades to the section being absent
      // rather than to a fabricated zero that looks like measured data.
      deps.stats === undefined ? Promise.resolve(null) : deps.stats.counts().catch(() => null),
    ]);
    reply.header('cache-control', 'no-store');
    return reply.code(200).send({
      budget,
      registrationMode: admission.ok ? admission.value.mode : 'unavailable',
      allowlistCount: admission.ok ? admission.value.allowlist.length : 0,
      ...(counts === null ? {} : { counts }),
      checkedAt: new Date().toISOString(),
    });
  });

  // --- Registration / admission (FE071/FE072) ------------------------------

  app.get('/console/v1/operator/registration', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    const config = await deps.admission.getConfig(operator.accountId);
    if (!config.ok)
      return reply.code(403).send(errorBody(config.error.code, config.error.message, request.id));
    const audit = await deps.admission.audit(operator.accountId, 100);
    reply.header('cache-control', 'no-store');
    return reply.code(200).send({
      mode: config.value.mode,
      allowlist: config.value.allowlist,
      audit: audit.ok ? audit.value : [],
    });
  });

  app.post('/console/v1/operator/registration/mode', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    if (!requireCsrf(request, reply, operator.csrfToken)) return;
    const body = (request.body ?? {}) as { mode?: unknown };
    const result = await deps.admission.setMode(operator.accountId, body.mode as never);
    if (!result.ok)
      return reply.code(400).send(errorBody(result.error.code, result.error.message, request.id));
    return reply.code(200).send(result.value);
  });

  app.post('/console/v1/operator/registration/allowlist', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    if (!requireCsrf(request, reply, operator.csrfToken)) return;
    const body = (request.body ?? {}) as { email?: unknown; note?: unknown };
    const result = await deps.admission.addEmail(
      operator.accountId,
      String(body.email ?? ''),
      body.note === undefined ? null : String(body.note),
    );
    if (!result.ok)
      return reply.code(400).send(errorBody(result.error.code, result.error.message, request.id));
    return reply.code(201).send(result.value);
  });

  app.delete('/console/v1/operator/registration/allowlist', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    if (!requireCsrf(request, reply, operator.csrfToken)) return;
    const body = (request.body ?? {}) as { email?: unknown };
    const result = await deps.admission.removeEmail(operator.accountId, String(body.email ?? ''));
    if (!result.ok)
      return reply.code(400).send(errorBody(result.error.code, result.error.message, request.id));
    return reply.code(200).send(result.value);
  });

  // --- Feature flags (FE069/FE072) -----------------------------------------

  app.get('/console/v1/operator/flags', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    const [declarations, rules] = await Promise.all([
      deps.flags.listDeclarations(),
      deps.flags.listRules(),
    ]);
    reply.header('cache-control', 'no-store');
    return reply.code(200).send({ declarations, rules });
  });

  app.get('/console/v1/operator/flags/:flagId/preview', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    const { flagId } = request.params as { flagId: string };
    const query = request.query as { region?: string; tenantId?: string; userId?: string };
    // The preview context is operator-supplied deliberately and only affects a
    // read-only simulation; it never changes enforcement.
    const decision = await deps.flags.preview(flagId, {
      platform: false,
      region: query.region ?? null,
      tenantId: query.tenantId ?? null,
      userId: query.userId ?? null,
    });
    if (!decision) return reply.code(404).send(errorBody('NOT_FOUND', 'unknown flag', request.id));
    reply.header('cache-control', 'no-store');
    return reply.code(200).send(decision);
  });

  app.get('/console/v1/operator/flags/:flagId/history', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    const { flagId } = request.params as { flagId: string };
    reply.header('cache-control', 'no-store');
    return reply.code(200).send({ history: await deps.flags.history(flagId) });
  });

  app.post('/console/v1/operator/flags/:flagId/rules', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    if (!requireCsrf(request, reply, operator.csrfToken)) return;
    const { flagId } = request.params as { flagId: string };
    const body = (request.body ?? {}) as {
      scope?: unknown;
      scopeId?: unknown;
      enabled?: unknown;
      reason?: unknown;
    };
    const result = await deps.flags.setRule({
      actorAccountId: operator.accountId,
      flagId,
      scope: body.scope as never,
      scopeId: body.scopeId === undefined || body.scopeId === null ? null : String(body.scopeId),
      enabled: body.enabled === true,
      reason: String(body.reason ?? ''),
    });
    if (!result.ok) {
      const status =
        result.error.code === 'PROTECTED' ? 422 : result.error.code === 'FORBIDDEN' ? 403 : 400;
      return reply
        .code(status)
        .send(errorBody(result.error.code, result.error.message, request.id));
    }
    return reply.code(201).send(result.value);
  });

  // --- Test budget (FE073/FE072) -------------------------------------------

  app.get('/console/v1/operator/budget', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    reply.header('cache-control', 'no-store');
    return reply.code(200).send(await deps.budget.status());
  });

  app.post('/console/v1/operator/budget/cap', async (request, reply) => {
    const operator = await requireOperator(request, reply);
    if (!operator) return;
    if (!requireCsrf(request, reply, operator.csrfToken)) return;
    const body = (request.body ?? {}) as { capMinor?: unknown; reason?: unknown };
    const result = await deps.budget.setCap(
      operator.accountId,
      String(body.capMinor ?? ''),
      String(body.reason ?? ''),
    );
    if (!result.ok)
      return reply.code(400).send(errorBody(result.error.code, result.error.message, request.id));
    return reply.code(200).send(result.value);
  });

  // --- Connections metadata (FE070/FE072) ----------------------------------

  if (deps.connections) {
    const connections = deps.connections;
    app.get('/console/v1/operator/workspaces/:workspaceId/connections', async (request, reply) => {
      const operator = await requireOperator(request, reply);
      if (!operator) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const list = await connections.list(operator.accountId, workspaceId);
      if (!list.ok) {
        return reply.code(403).send(errorBody(list.error.code, list.error.message, request.id));
      }
      // Metadata only; the projection never carries a secret value.
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({ connections: list.value });
    });
  }

  // --- Support inbox (FE066/FE067) -----------------------------------------

  if (deps.support) {
    const support = deps.support;

    app.get('/console/v1/operator/support/tickets', async (request, reply) => {
      const operator = await requireOperator(request, reply);
      if (!operator) return;
      const query = request.query as Record<string, string | undefined>;
      const result = await support.listOperatorQueue(operator.accountId, {
        ...(query['status'] ? { status: query['status'] } : {}),
        ...(query['unassigned'] === 'true' ? { unassignedOnly: true } : {}),
        limit: Number(query['limit'] ?? 25),
        offset: Number(query['offset'] ?? 0),
      });
      if (!result.ok)
        return reply.code(403).send(errorBody(result.error.code, result.error.message, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });

    app.get('/console/v1/operator/support/tickets/:ticketId', async (request, reply) => {
      const operator = await requireOperator(request, reply);
      if (!operator) return;
      const { ticketId } = request.params as { ticketId: string };
      const result = await support.getOperatorTicket(operator.accountId, ticketId);
      if (!result.ok) {
        const code = result.error.code === 'NOT_FOUND' ? 404 : 403;
        return reply
          .code(code)
          .send(errorBody(result.error.code, result.error.message, request.id));
      }
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });

    app.post('/console/v1/operator/support/tickets/:ticketId/assign', async (request, reply) => {
      const operator = await requireOperator(request, reply);
      if (!operator) return;
      if (!requireCsrf(request, reply, operator.csrfToken)) return;
      const { ticketId } = request.params as { ticketId: string };
      const body = (request.body ?? {}) as { assigneeAccountId?: unknown };
      if (body.assigneeAccountId !== null && typeof body.assigneeAccountId !== 'string') {
        return reply
          .code(400)
          .send(errorBody('INVALID_REQUEST', 'assigneeAccountId is required', request.id));
      }
      const result = await support.assign(
        operator.accountId,
        ticketId,
        (body.assigneeAccountId as string | null) ?? null,
      );
      if (!result.ok)
        return reply
          .code(result.error.code === 'NOT_FOUND' ? 404 : 400)
          .send(errorBody(result.error.code, result.error.message, request.id));
      return reply.code(200).send(result.value);
    });

    app.post('/console/v1/operator/support/tickets/:ticketId/status', async (request, reply) => {
      const operator = await requireOperator(request, reply);
      if (!operator) return;
      if (!requireCsrf(request, reply, operator.csrfToken)) return;
      const { ticketId } = request.params as { ticketId: string };
      const body = (request.body ?? {}) as { status?: unknown };
      const result = await support.setStatus(
        operator.accountId,
        ticketId,
        String(body.status ?? ''),
      );
      if (!result.ok)
        return reply
          .code(
            result.error.code === 'NOT_FOUND' ? 404 : result.error.code === 'CONFLICT' ? 409 : 400,
          )
          .send(errorBody(result.error.code, result.error.message, request.id));
      return reply.code(200).send(result.value);
    });

    app.post('/console/v1/operator/support/tickets/:ticketId/messages', async (request, reply) => {
      const operator = await requireOperator(request, reply);
      if (!operator) return;
      if (!requireCsrf(request, reply, operator.csrfToken)) return;
      const { ticketId } = request.params as { ticketId: string };
      const body = (request.body ?? {}) as { body?: unknown; visibility?: unknown };
      const result = await support.operatorReply(
        operator.accountId,
        ticketId,
        String(body.body ?? ''),
        String(body.visibility ?? 'public'),
      );
      if (!result.ok)
        return reply
          .code(result.error.code === 'NOT_FOUND' ? 404 : 400)
          .send(errorBody(result.error.code, result.error.message, request.id));
      return reply.code(201).send(result.value);
    });
  }

  void deps.metrics;
}
