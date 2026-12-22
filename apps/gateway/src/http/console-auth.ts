// Console identity HTTP surface (FE015): login start, OIDC callback, logout,
// session and profile. These are presentation adapters over the identity
// service; they carry no business rules of their own.
import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type {
  ApplicationService,
  IdentityError,
  IdentityService,
  KeyService,
  SessionView,
  WorkspaceService,
} from '../modules/identity/public.js';
import type { PolicyService } from '../modules/access/public.js';
import type { ActivityService } from '../modules/invocation/public.js';
import type { UsageService } from '../modules/invocation/public.js';
import type { BillingService } from '../modules/billing/public.js';
import type { ReadinessService } from '../modules/readiness/public.js';
import type { ToolLibraryService } from '../modules/tools/public.js';
import type { SupportService, CustomerTicketView } from '../modules/support/public.js';
import type { ManagementService } from '../modules/management/public.js';
import { SESSION_COOKIE } from '../modules/identity/public.js';
import type { MetricsRegistry } from '../platform/metrics.js';

type PasswordAuthService = {
  register(input: {
    email: string;
    password: string;
    fullName: string;
    company?: string | undefined;
    role?: string | undefined;
    intendedUse?: string | undefined;
    bio?: string | undefined;
  }): Promise<{ ok: true; value: unknown } | { ok: false; code: string; message: string }>;
  verifyEmail(input: {
    email: string;
    code: string;
    userAgent?: string | undefined;
  }): Promise<
    | { ok: true; value: { setCookie: string; csrfToken: string; expiresAt: string } }
    | { ok: false; code: string; message: string }
  >;
  resendVerification(
    email: string,
  ): Promise<{ ok: true; value: unknown } | { ok: false; code: string; message: string }>;
  login(input: {
    email: string;
    password: string;
    userAgent?: string | undefined;
  }): Promise<
    | { ok: true; value: { setCookie: string; csrfToken: string; expiresAt: string } }
    | { ok: false; code: string; message: string }
  >;
  requestRecovery(
    email: string,
  ): Promise<{ ok: true; value: unknown } | { ok: false; code: string; message: string }>;
  resetPassword(input: {
    email: string;
    code: string;
    password: string;
  }): Promise<{ ok: true; value: unknown } | { ok: false; code: string; message: string }>;
};

export interface ConsoleAuthDeps {
  readonly service?: IdentityService | undefined;
  readonly cookieSecure: boolean;
  readonly callbackUri?: string;
  readonly passwordAuth?: PasswordAuthService | undefined;
  /** Public presentation hints derived from runtime configuration, never secrets. */
  readonly googleSignIn?: boolean;
  readonly federatedLoginEnabled?: boolean;
  readonly emailDeliveryMode?: 'console' | 'disabled';
  /** Workspace/membership surface (FE016). Absent means those routes are not registered. */
  readonly workspaces?: WorkspaceService | undefined;
  /** Application surface (FE017). Absent means those routes are not registered. */
  readonly applications?: ApplicationService | undefined;
  /** Key lifecycle surface (FE018). Absent means those routes are not registered. */
  readonly keys?: KeyService | undefined;
  /** Policy management surface (FE019). Absent means those routes are not registered. */
  readonly policies?: PolicyService | undefined;
  /** Activity read surface (FE023). Absent means those routes are not registered. */
  readonly activity?: ActivityService | undefined;
  /** Usage/limits surface (FE024). Absent means those routes are not registered. */
  readonly usage?: UsageService | undefined;
  /** Mock-billing sandbox (FE027). Absent means those routes are not registered. */
  readonly billing?: BillingService | undefined;
  /** Provider/service readiness (FE021). Absent means those routes are not registered. */
  readonly readiness?: ReadinessService | undefined;
  /** Tool library (FE022). Absent means those routes are not registered. */
  readonly tools?: ToolLibraryService | undefined;
  /** Customer support tickets (FE066). Absent means those routes are not registered. */
  readonly support?: SupportService | undefined;
  /** Audit, retention, export and deletion (FE025). Absent means those routes are not registered. */
  readonly management?: ManagementService | undefined;
  /** Model browser (FE039). Absent means the route is not registered. */
  readonly models?: ModelBrowser | undefined;
  /** BYOK connection metadata (FE021). Absent means the route is not registered. */
  readonly connections?: ConnectionLister | undefined;
  readonly metrics?: MetricsRegistry | undefined;
}

/**
 * The model browser's projection, declared as the shape this layer renders rather than
 * as the catalog service, so the console routes depend on what they actually use.
 * `main.ts` injects the implementation.
 */
export interface ModelBrowser {
  list(input: { workspaceId: string; availability?: string; provider?: string }): Promise<
    | {
        ok: true;
        value: {
          models: readonly unknown[];
          catalogStatus: string;
        };
      }
    | { ok: false; error: { code: string; message: string; retryable: boolean } }
  >;
}

/**
 * Workspace-scoped BYOK connection metadata. The injected service authorises by
 * membership and the `connection:read` permission, so a session route needs no
 * operator check; the projection never carries a secret value.
 */
export interface ConnectionLister {
  list(input: {
    accountId: string;
    workspaceId: string;
  }): Promise<
    | { ok: true; value: readonly unknown[] }
    | { ok: false; error: { code: string; message: string; retryable: boolean } }
  >;
}

const STATUS: Record<IdentityError['code'], number> = {
  UNAUTHENTICATED: 401,
  SESSION_EXPIRED: 401,
  IDENTITY_PROVIDER_UNAVAILABLE: 503,
  FORBIDDEN: 403,
  INVALID_REQUEST: 400,
  CONFLICT: 409,
  STALE_REVISION: 409,
  NOT_FOUND: 404,
};

const POLICY_STATUS = {
  ...STATUS,
  // A duplicate immutable publication is a conflict on an existing resource, and the
  // store now reports it as `IDEMPOTENCY_CONFLICT` rather than as malformed input.
  IDEMPOTENCY_CONFLICT: 409,
  POLICY_WIDENING_DENIED: 422,
} as const;

function errorBody(
  error: { code: string; message: string; retryable: boolean },
  requestId: string,
): unknown {
  return { error: { ...error, requestId } };
}

/**
 * Map a service error code onto an HTTP status, falling back rather than throwing.
 *
 * Other modules' error codes are deliberately not all present in `STATUS` (which is the
 * identity vocabulary), and an unrecognised code arriving from a service is not a reason
 * to turn a 403 into a 500.
 */
function statusForCode(code: string, fallback: number): number {
  return (STATUS as Record<string, number>)[code] ?? fallback;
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

function sessionContext(
  view: SessionView,
  workspaces: { workspaceId: string; name: string; role: string }[],
) {
  return {
    accountId: view.accountId,
    email: view.account.primaryEmail,
    emailVerified: view.account.emailVerified,
    displayName: view.account.displayName,
    principalKind: 'human' as const,
    workspaces,
    expiresAt: view.expiresAt.toISOString(),
    csrfToken: view.csrfToken,
  };
}

function profileBody(account: SessionView['account']) {
  return {
    accountId: account.accountId,
    fullName: account.fullName,
    email: account.primaryEmail,
    company: account.company,
    role: account.role,
    intendedUse: account.intendedUse,
    bio: account.bio,
    createdAt: account.createdAt.toISOString(),
    updatedAt: account.updatedAt.toISOString(),
  };
}

export function registerConsoleAuthRoutes(app: FastifyInstance, deps: ConsoleAuthDeps): void {
  const { service } = deps;
  app.get('/console/v1/auth/methods', async (_request, reply) => {
    reply.header('cache-control', 'no-store');
    return {
      password: Boolean(deps.passwordAuth),
      google: Boolean(service && deps.googleSignIn),
      emailDelivery: deps.emailDeliveryMode ?? 'disabled',
    };
  });
  const requireIdentityService = (): IdentityService => {
    if (!service) throw new Error('OIDC identity service is not configured');
    return service;
  };
  const requireSession = async (
    request: FastifyRequest,
    reply: FastifyReply,
  ): Promise<SessionView | undefined> => {
    if (!service) {
      reply.code(503).send({
        error: {
          code: 'IDENTITY_PROVIDER_UNAVAILABLE',
          message: 'identity service is not configured',
        },
      });
      return undefined;
    }
    const token = readCookie(request, SESSION_COOKIE);
    const verified = await service.verifySession(token);
    if (!verified.ok) {
      reply.code(STATUS[verified.error.code]).send(errorBody(verified.error, request.id));
      return undefined;
    }
    return verified.value;
  };

  function assertCsrf(request: FastifyRequest, reply: FastifyReply, expected: string): boolean {
    const presented = request.headers['x-csrf-token'];
    if (typeof presented !== 'string' || presented !== expected) {
      reply
        .code(403)
        .send(
          errorBody(
            { code: 'FORBIDDEN', message: 'missing or invalid CSRF token', retryable: false },
            request.id,
          ),
        );
      return false;
    }
    return true;
  }

  app.get('/console/v1/auth/login', async (request, reply) => {
    if (!service || deps.federatedLoginEnabled === false)
      return reply.code(503).send({ error: 'Federated sign-in is not configured' });
    const query = request.query as { returnTo?: string };
    const started = await requireIdentityService().startLogin({
      returnTo: query.returnTo,
    });
    if (!started.ok) {
      return reply.code(STATUS[started.error.code]).send(errorBody(started.error, request.id));
    }
    deps.metrics?.increment('heimdall_console_auth_total', { step: 'start', result: 'ok' });
    return reply.redirect(started.value.authorizeUrl, 302);
  });

  app.get('/console/v1/auth/callback', async (request, reply) => {
    if (!service) return reply.redirect('/signin?error=google_unavailable', 302);
    const query = request.query as { code?: string; state?: string; error?: string };
    if (query.error || !query.code || !query.state) {
      deps.metrics?.increment('heimdall_console_auth_total', {
        step: 'callback',
        result: 'denied',
      });
      return reply.redirect('/signin?error=access_denied', 302);
    }
    const completed = await requireIdentityService().completeLogin({
      state: query.state,
      code: query.code,
      ...(deps.callbackUri === undefined ? {} : { redirectUri: deps.callbackUri }),
      ...(request.headers['user-agent'] === undefined
        ? {}
        : { userAgent: request.headers['user-agent'] }),
    });
    if (!completed.ok) {
      deps.metrics?.increment('heimdall_console_auth_total', {
        step: 'callback',
        result: 'failed',
      });
      return reply.redirect('/signin?error=login_failed', 302);
    }
    reply.header('set-cookie', completed.value.setCookie);
    reply.header('cache-control', 'no-store');
    deps.metrics?.increment('heimdall_console_auth_total', { step: 'callback', result: 'ok' });
    // The session token is never placed in the URL; only the return path is.
    return reply.redirect(completed.value.returnTo, 302);
  });

  if (deps.passwordAuth) {
    const password = deps.passwordAuth;
    const respond = (
      reply: FastifyReply,
      result: { ok: true; value: unknown } | { ok: false; code: string; message: string },
      successStatus = 200,
    ) => {
      if (!result.ok) {
        const status =
          result.code === 'CONFLICT'
            ? 409
            : result.code === 'FORBIDDEN'
              ? 403
              : result.code === 'UNAVAILABLE'
                ? 503
                : 400;
        return reply.code(status).send({ error: { code: result.code, message: result.message } });
      }
      if (result.value && typeof result.value === 'object' && 'setCookie' in result.value) {
        const session = result.value as { setCookie: string; csrfToken: string; expiresAt: string };
        reply.header('set-cookie', session.setCookie).header('cache-control', 'no-store');
        return reply
          .code(successStatus)
          .send({ csrfToken: session.csrfToken, expiresAt: session.expiresAt });
      }
      return reply.code(successStatus).send(result.value);
    };
    app.post('/console/v1/auth/register', async (request, reply) => {
      const body = (request.body ?? {}) as Record<string, unknown>;
      if (
        typeof body['email'] !== 'string' ||
        typeof body['password'] !== 'string' ||
        typeof body['fullName'] !== 'string'
      )
        return reply.code(400).send({
          error: { code: 'INVALID', message: 'email, password and fullName are required' },
        });
      const optional = (key: string) =>
        typeof body[key] === 'string' ? (body[key] as string) : undefined;
      return respond(
        reply,
        await password.register({
          email: body['email'],
          password: body['password'],
          fullName: body['fullName'],
          ...(optional('company') === undefined ? {} : { company: optional('company') }),
          ...(optional('role') === undefined ? {} : { role: optional('role') }),
          ...(optional('intendedUse') === undefined
            ? {}
            : { intendedUse: optional('intendedUse') }),
          ...(optional('bio') === undefined ? {} : { bio: optional('bio') }),
        }),
        201,
      );
    });
    app.post('/console/v1/auth/email/verify', async (request, reply) => {
      const body = (request.body ?? {}) as { email?: unknown; code?: unknown };
      if (typeof body.email !== 'string' || typeof body.code !== 'string')
        return reply
          .code(400)
          .send({ error: { code: 'INVALID', message: 'email and code are required' } });
      return respond(
        reply,
        await password.verifyEmail({
          email: body.email,
          code: body.code,
          ...(typeof request.headers['user-agent'] === 'string'
            ? { userAgent: request.headers['user-agent'] }
            : {}),
        }),
      );
    });
    app.post('/console/v1/auth/email/resend', async (request, reply) => {
      const body = (request.body ?? {}) as { email?: unknown };
      if (typeof body.email !== 'string')
        return reply.code(400).send({ error: { code: 'INVALID', message: 'email is required' } });
      return respond(reply, await password.resendVerification(body.email));
    });
    app.post('/console/v1/auth/password/login', async (request, reply) => {
      const body = (request.body ?? {}) as { email?: unknown; password?: unknown };
      if (typeof body.email !== 'string' || typeof body.password !== 'string')
        return reply
          .code(400)
          .send({ error: { code: 'INVALID', message: 'email and password are required' } });
      return respond(
        reply,
        await password.login({
          email: body.email,
          password: body.password,
          ...(typeof request.headers['user-agent'] === 'string'
            ? { userAgent: request.headers['user-agent'] }
            : {}),
        }),
      );
    });
    app.post('/console/v1/auth/password/recovery', async (request, reply) => {
      const body = (request.body ?? {}) as { email?: unknown };
      if (typeof body.email !== 'string')
        return reply.code(400).send({ error: { code: 'INVALID', message: 'email is required' } });
      return respond(reply, await password.requestRecovery(body.email));
    });
    app.post('/console/v1/auth/password/reset', async (request, reply) => {
      const body = (request.body ?? {}) as { email?: unknown; code?: unknown; password?: unknown };
      if (
        typeof body.email !== 'string' ||
        typeof body.code !== 'string' ||
        typeof body.password !== 'string'
      )
        return reply
          .code(400)
          .send({ error: { code: 'INVALID', message: 'email, code and password are required' } });
      return respond(
        reply,
        await password.resetPassword({
          email: body.email,
          code: body.code,
          password: body.password,
        }),
      );
    });
  }

  app.post('/console/v1/auth/logout', async (request, reply) => {
    const session = await requireSession(request, reply);
    if (!session) return;
    if (!assertCsrf(request, reply, session.csrfToken)) return;
    const token = readCookie(request, SESSION_COOKIE);
    const result = await requireIdentityService().logout(token);
    reply.header('set-cookie', result.ok ? result.value.clearCookie : '');
    reply.header('cache-control', 'no-store');
    return reply.code(200).send({ ok: true });
  });

  app.get('/console/v1/session', async (request, reply) => {
    const session = await requireSession(request, reply);
    if (!session) return;
    let workspaces: { workspaceId: string; name: string; role: string }[] = [];
    if (deps.workspaces) {
      const list = await deps.workspaces.list(session.accountId);
      if (list.ok) {
        workspaces = list.value.map((w) => ({
          workspaceId: w.workspaceId,
          name: w.name,
          role: w.role,
        }));
      }
    }
    reply.header('cache-control', 'no-store');
    return reply.code(200).send(sessionContext(session, workspaces));
  });

  app.get('/console/v1/profile', async (request, reply) => {
    const session = await requireSession(request, reply);
    if (!session) return;
    reply.header('cache-control', 'no-store');
    return reply.code(200).send(profileBody(session.account));
  });

  app.patch('/console/v1/profile', async (request, reply) => {
    const session = await requireSession(request, reply);
    if (!session) return;
    if (!assertCsrf(request, reply, session.csrfToken)) return;
    const body = (request.body ?? {}) as Record<string, unknown>;
    const patch: {
      fullName?: string;
      company?: string | null;
      role?: string | null;
      intendedUse?: string | null;
      bio?: string | null;
    } = {};
    if (typeof body['fullName'] === 'string') patch.fullName = body['fullName'];
    for (const key of ['company', 'role', 'intendedUse', 'bio'] as const) {
      if (key in body) {
        const value = body[key];
        if (value !== null && typeof value !== 'string') {
          return reply.code(400).send(
            errorBody(
              {
                code: 'INVALID_REQUEST',
                message: `${key} must be a string or null`,
                retryable: false,
              },
              request.id,
            ),
          );
        }
        patch[key] = value as string | null;
      }
    }
    const updated = await requireIdentityService().updateProfile(session.accountId, patch);
    if (!updated.ok) {
      return reply.code(STATUS[updated.error.code]).send(errorBody(updated.error, request.id));
    }
    return reply.code(200).send(profileBody(updated.value));
  });

  // --- Sessions (FE050) ----------------------------------------------------

  app.get('/console/v1/sessions', async (request, reply) => {
    const session = await requireSession(request, reply);
    if (!session) return;
    const listed = await requireIdentityService().listSessions(session.accountId);
    if (!listed.ok)
      return reply.code(STATUS[listed.error.code]).send(errorBody(listed.error, request.id));
    reply.header('cache-control', 'no-store');
    return reply.code(200).send({
      sessions: listed.value,
      currentSessionId: session.sessionId,
    });
  });

  app.delete('/console/v1/sessions/:sessionId', async (request, reply) => {
    const session = await requireSession(request, reply);
    if (!session) return;
    if (!assertCsrf(request, reply, session.csrfToken)) return;
    const { sessionId } = request.params as { sessionId: string };
    const revoked = await requireIdentityService().revokeSessionById(session.accountId, sessionId);
    if (!revoked.ok)
      return reply.code(STATUS[revoked.error.code]).send(errorBody(revoked.error, request.id));
    return reply.code(200).send({ revoked: true });
  });

  if (deps.workspaces) {
    const workspaces = deps.workspaces;

    const workspaceListBody = (list: Awaited<ReturnType<typeof workspaces.list>>) =>
      list.ok
        ? {
            workspaces: list.value.map((w) => ({
              workspaceId: w.workspaceId,
              name: w.name,
              role: w.role,
              status: w.status,
              createdAt: w.createdAt.toISOString(),
              memberCount: w.memberCount,
              applicationCount: w.applicationCount,
            })),
            pagination: { limit: 100 },
          }
        : undefined;

    app.get('/console/v1/workspaces', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const list = await workspaces.list(session.accountId);
      if (!list.ok)
        return reply.code(STATUS[list.error.code]).send(errorBody(list.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(workspaceListBody(list));
    });

    app.post('/console/v1/workspaces', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const body = (request.body ?? {}) as { name?: unknown };
      const created = await workspaces.bootstrap(session.accountId, String(body.name ?? ''));
      if (!created.ok)
        return reply.code(STATUS[created.error.code]).send(errorBody(created.error, request.id));
      return reply
        .code(201)
        .send({ workspaceId: created.value.workspaceId, created: created.value.created });
    });

    app.get('/console/v1/workspaces/:workspaceId', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const workspace = await workspaces.get(session.accountId, workspaceId);
      if (!workspace.ok)
        return reply
          .code(STATUS[workspace.error.code])
          .send(errorBody(workspace.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        workspaceId: workspace.value.workspaceId,
        name: workspace.value.name,
        role: workspace.value.role,
        status: workspace.value.status,
        createdAt: workspace.value.createdAt.toISOString(),
        memberCount: workspace.value.memberCount,
        applicationCount: workspace.value.applicationCount,
      });
    });

    app.get('/console/v1/workspaces/:workspaceId/members', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const members = await workspaces.listMembers(session.accountId, workspaceId);
      if (!members.ok)
        return reply.code(STATUS[members.error.code]).send(errorBody(members.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        members: members.value.map((m) => ({
          membershipId: m.membershipId,
          workspaceId: m.workspaceId,
          accountId: m.accountId,
          email: m.email,
          displayName: m.displayName,
          role: m.role,
          status: m.status,
          joinedAt: m.joinedAt.toISOString(),
          lastActiveAt: null,
        })),
        pagination: { limit: 100 },
      });
    });

    app.post('/console/v1/workspaces/:workspaceId/invitations', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as { email?: unknown; role?: unknown };
      const invited = await workspaces.invite({
        actorAccountId: session.accountId,
        workspaceId,
        email: String(body.email ?? ''),
        role: body.role as never,
      });
      if (!invited.ok)
        return reply.code(STATUS[invited.error.code]).send(errorBody(invited.error, request.id));
      return reply.code(201).send({
        invitationId: invited.value.invitation.invitationId,
        workspaceId: invited.value.invitation.workspaceId,
        email: invited.value.invitation.email,
        role: invited.value.invitation.role,
        status: invited.value.invitation.status,
        createdAt: invited.value.invitation.createdAt.toISOString(),
        expiresAt: invited.value.invitation.expiresAt.toISOString(),
        // One-time token for the delivery adapter (FE051); never logged.
        ...(invited.value.token === '' ? {} : { token: invited.value.token }),
      });
    });

    app.post('/console/v1/invitations/:token/accept', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { token } = request.params as { token: string };
      const accepted = await workspaces.accept(session.accountId, token);
      if (!accepted.ok)
        return reply.code(STATUS[accepted.error.code]).send(errorBody(accepted.error, request.id));
      return reply.code(200).send({
        membershipId: accepted.value.membershipId,
        workspaceId: accepted.value.workspaceId,
        accountId: accepted.value.accountId,
        role: accepted.value.role,
        status: accepted.value.status,
      });
    });

    app.patch(
      '/console/v1/workspaces/:workspaceId/members/:membershipId',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, membershipId } = request.params as {
          workspaceId: string;
          membershipId: string;
        };
        const body = (request.body ?? {}) as { role?: unknown };
        const changed = await workspaces.changeRole({
          actorAccountId: session.accountId,
          workspaceId,
          membershipId,
          role: body.role as never,
        });
        if (!changed.ok)
          return reply.code(STATUS[changed.error.code]).send(errorBody(changed.error, request.id));
        return reply
          .code(200)
          .send({ membershipId: changed.value.membershipId, role: changed.value.role });
      },
    );

    app.delete(
      '/console/v1/workspaces/:workspaceId/members/:membershipId',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, membershipId } = request.params as {
          workspaceId: string;
          membershipId: string;
        };
        const removed = await workspaces.removeMember({
          actorAccountId: session.accountId,
          workspaceId,
          membershipId,
        });
        if (!removed.ok)
          return reply.code(STATUS[removed.error.code]).send(errorBody(removed.error, request.id));
        return reply.code(200).send({ ok: true });
      },
    );

    app.post(
      '/console/v1/workspaces/:workspaceId/invitations/:invitationId/revoke',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, invitationId } = request.params as {
          workspaceId: string;
          invitationId: string;
        };
        const revoked = await workspaces.revokeInvitation({
          actorAccountId: session.accountId,
          workspaceId,
          invitationId,
        });
        if (!revoked.ok)
          return reply.code(STATUS[revoked.error.code]).send(errorBody(revoked.error, request.id));
        return reply.code(200).send({ ok: true });
      },
    );
  }

  if (deps.applications) {
    const applications = deps.applications;

    const applicationBody = (a: {
      applicationId: string;
      workspaceId: string;
      name: string;
      profile: string;
      environment: string;
      policyVersion: string | null;
      status: string;
      revision: number;
      createdAt: Date;
      updatedAt: Date;
    }) => ({
      applicationId: a.applicationId,
      workspaceId: a.workspaceId,
      name: a.name,
      profile: a.profile,
      environment: a.environment,
      policyVersion: a.policyVersion,
      status: a.status,
      revision: a.revision,
      createdAt: a.createdAt.toISOString(),
      updatedAt: a.updatedAt.toISOString(),
    });

    app.get('/console/v1/workspaces/:workspaceId/applications', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const list = await applications.list(session.accountId, workspaceId);
      if (!list.ok)
        return reply.code(STATUS[list.error.code]).send(errorBody(list.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply
        .code(200)
        .send({ applications: list.value.map(applicationBody), pagination: { limit: 100 } });
    });

    app.post('/console/v1/workspaces/:workspaceId/applications', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as {
        name?: unknown;
        profile?: unknown;
        environment?: unknown;
      };
      const created = await applications.create({
        actorAccountId: session.accountId,
        workspaceId,
        name: String(body.name ?? ''),
        profile: body.profile as never,
        environment: body.environment as never,
      });
      if (!created.ok)
        return reply.code(STATUS[created.error.code]).send(errorBody(created.error, request.id));
      return reply.code(201).send(applicationBody(created.value));
    });

    app.get(
      '/console/v1/workspaces/:workspaceId/applications/:applicationId',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        const { workspaceId, applicationId } = request.params as {
          workspaceId: string;
          applicationId: string;
        };
        const found = await applications.get(session.accountId, workspaceId, applicationId);
        if (!found.ok)
          return reply.code(STATUS[found.error.code]).send(errorBody(found.error, request.id));
        reply.header('cache-control', 'no-store');
        return reply.code(200).send(applicationBody(found.value));
      },
    );

    app.patch(
      '/console/v1/workspaces/:workspaceId/applications/:applicationId',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, applicationId } = request.params as {
          workspaceId: string;
          applicationId: string;
        };
        const body = (request.body ?? {}) as {
          expectedRevision?: unknown;
          name?: unknown;
          environment?: unknown;
          policyVersion?: unknown;
          status?: unknown;
        };
        const patch: {
          name?: string;
          environment?: never;
          policyVersion?: string | null;
          status?: 'active' | 'archived';
        } = {};
        if (typeof body.name === 'string') patch.name = body.name;
        if (body.environment !== undefined) patch.environment = body.environment as never;
        if ('policyVersion' in body) {
          patch.policyVersion = body.policyVersion === null ? null : String(body.policyVersion);
        }
        if (body.status === 'active' || body.status === 'archived') patch.status = body.status;
        const updated = await applications.update({
          actorAccountId: session.accountId,
          workspaceId,
          applicationId,
          expectedRevision: Number(body.expectedRevision ?? 0),
          patch,
        });
        if (!updated.ok)
          return reply.code(STATUS[updated.error.code]).send(errorBody(updated.error, request.id));
        return reply.code(200).send(applicationBody(updated.value));
      },
    );
  }

  if (deps.keys) {
    const keys = deps.keys;

    const keyBody = (
      k: {
        publicId: string;
        prefix: string;
        name: string;
        tenantId?: string;
        workspaceId?: string;
        applicationId: string | null;
        createdAt: Date;
        expiresAt: Date | null;
        lastUsedAt: Date | null;
        status: string;
        createdByAccountId: string | null;
      },
      workspaceId: string,
    ) => ({
      keyId: k.publicId,
      publicId: k.publicId,
      prefix: k.prefix,
      name: k.name,
      workspaceId: k.workspaceId ?? k.tenantId ?? workspaceId,
      applicationId: k.applicationId,
      createdAt: k.createdAt.toISOString(),
      expiresAt: k.expiresAt === null ? null : k.expiresAt.toISOString(),
      lastUsedAt: k.lastUsedAt === null ? null : k.lastUsedAt.toISOString(),
      status: k.status,
      createdByAccountId: k.createdByAccountId,
    });

    app.get(
      '/console/v1/workspaces/:workspaceId/applications/:applicationId/keys',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        const { workspaceId, applicationId } = request.params as {
          workspaceId: string;
          applicationId: string;
        };
        const list = await keys.list(session.accountId, workspaceId, applicationId);
        if (!list.ok)
          return reply.code(STATUS[list.error.code]).send(errorBody(list.error, request.id));
        reply.header('cache-control', 'no-store');
        return reply.code(200).send({
          keys: list.value.map((k) => keyBody(k, workspaceId)),
          pagination: { limit: 100 },
        });
      },
    );

    app.post(
      '/console/v1/workspaces/:workspaceId/applications/:applicationId/keys',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, applicationId } = request.params as {
          workspaceId: string;
          applicationId: string;
        };
        const body = (request.body ?? {}) as { name?: unknown; expiresAt?: unknown };
        const expiresAtMs = typeof body.expiresAt === 'string' ? Date.parse(body.expiresAt) : null;
        if (expiresAtMs !== null && Number.isNaN(expiresAtMs)) {
          return reply.code(400).send(
            errorBody(
              {
                code: 'INVALID_REQUEST',
                message: 'expiresAt must be an ISO timestamp',
                retryable: false,
              },
              request.id,
            ),
          );
        }
        const created = await keys.create({
          actorAccountId: session.accountId,
          workspaceId,
          applicationId,
          name: String(body.name ?? ''),
          expiresAtMs,
        });
        if (!created.ok)
          return reply.code(STATUS[created.error.code]).send(errorBody(created.error, request.id));
        reply.header('cache-control', 'no-store');
        return reply.code(201).send({
          key: keyBody(created.value.record, workspaceId),
          secret: created.value.key,
          warning: 'This secret is shown once. Store it securely; it cannot be retrieved again.',
        });
      },
    );

    app.post(
      '/console/v1/workspaces/:workspaceId/applications/:applicationId/keys/:keyId/revoke',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, applicationId, keyId } = request.params as {
          workspaceId: string;
          applicationId: string;
          keyId: string;
        };
        const revoked = await keys.revoke({
          actorAccountId: session.accountId,
          workspaceId,
          applicationId,
          keyId,
        });
        if (!revoked.ok)
          return reply.code(STATUS[revoked.error.code]).send(errorBody(revoked.error, request.id));
        return reply.code(200).send({ ok: true });
      },
    );

    app.post(
      '/console/v1/workspaces/:workspaceId/applications/:applicationId/keys/:keyId/rotate',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, applicationId, keyId } = request.params as {
          workspaceId: string;
          applicationId: string;
          keyId: string;
        };
        const body = (request.body ?? {}) as { revokeOld?: unknown };
        const rotated = await keys.rotate({
          actorAccountId: session.accountId,
          workspaceId,
          applicationId,
          keyId,
          revokeOld: body.revokeOld === true,
        });
        if (!rotated.ok)
          return reply.code(STATUS[rotated.error.code]).send(errorBody(rotated.error, request.id));
        reply.header('cache-control', 'no-store');
        return reply.code(201).send({
          key: keyBody(rotated.value.record, workspaceId),
          secret: rotated.value.key,
          revokedOld: rotated.value.revokedOld,
          warning: 'This secret is shown once. The previous key remains valid until revoked.',
        });
      },
    );
  }

  if (deps.policies) {
    const policies = deps.policies;

    const policyBody = (p: {
      version: string;
      rule: unknown;
      active: boolean;
      createdAt: Date;
    }) => ({
      policyId: `pol_${p.version}`,
      workspaceId: '',
      version: p.version,
      active: p.active,
      rule: p.rule,
      createdAt: p.createdAt.toISOString(),
      createdByAccountId: null,
      parentVersion: null,
    });

    app.get('/console/v1/workspaces/:workspaceId/policies', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const list = await policies.list(session.accountId, workspaceId);
      if (!list.ok)
        return reply.code(POLICY_STATUS[list.error.code]).send(errorBody(list.error, request.id));
      const active = list.value.find((v) => v.active)?.version ?? null;
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        versions: list.value.map(policyBody),
        activeVersion: active,
        pagination: { limit: 200 },
      });
    });

    app.get('/console/v1/workspaces/:workspaceId/policies/:version', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId, version } = request.params as { workspaceId: string; version: string };
      const found = await policies.get(session.accountId, workspaceId, version);
      if (!found.ok)
        return reply.code(POLICY_STATUS[found.error.code]).send(errorBody(found.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(policyBody(found.value));
    });

    app.get(
      '/console/v1/workspaces/:workspaceId/policies/:version/diff/:other',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        const { workspaceId, version, other } = request.params as {
          workspaceId: string;
          version: string;
          other: string;
        };
        const result = await policies.diff(session.accountId, workspaceId, version, other);
        if (!result.ok)
          return reply
            .code(POLICY_STATUS[result.error.code])
            .send(errorBody(result.error, request.id));
        reply.header('cache-control', 'no-store');
        return reply.code(200).send({ changes: result.value });
      },
    );

    app.post('/console/v1/workspaces/:workspaceId/policies/publish', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as {
        version?: unknown;
        rule?: unknown;
        expectedActiveVersion?: unknown;
      };
      if (typeof body.version !== 'string' || body.rule === undefined) {
        return reply.code(400).send(
          errorBody(
            {
              code: 'INVALID_REQUEST',
              message: 'version and rule are required',
              retryable: false,
            },
            request.id,
          ),
        );
      }
      const published = await policies.publish({
        actorAccountId: session.accountId,
        workspaceId,
        version: body.version,
        rule: body.rule as never,
        ...(body.expectedActiveVersion === undefined
          ? {}
          : { expectedActiveVersion: body.expectedActiveVersion as string | null }),
      });
      if (!published.ok) {
        return reply
          .code(POLICY_STATUS[published.error.code])
          .send(errorBody(published.error, request.id));
      }
      return reply.code(201).send(policyBody(published.value));
    });
  }

  if (deps.activity) {
    const activity = deps.activity;

    const activityBody = (item: {
      requestId: string;
      workspaceId: string;
      applicationId: string | null;
      keyPublicId: string | null;
      status: string;
      selectedCandidateId: string | null;
      actualCandidateId: string | null;
      fallbackUsed: boolean;
      startedAt: Date;
      durationMs: number | null;
      selectedToolIds: readonly string[];
      outcome: string | null;
      contentRetained: boolean;
    }) => ({
      requestId: item.requestId,
      workspaceId: item.workspaceId,
      applicationId: item.applicationId,
      keyPublicId: item.keyPublicId,
      status: item.status,
      selectedCandidateId: item.selectedCandidateId,
      actualCandidateId: item.actualCandidateId,
      fallbackUsed: item.fallbackUsed,
      startedAt: item.startedAt.toISOString(),
      durationMs: item.durationMs,
      selectedToolIds: item.selectedToolIds,
      outcome: item.outcome,
      contentRetained: item.contentRetained,
    });

    app.get('/console/v1/workspaces/:workspaceId/activity', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const query = request.query as Record<string, string | undefined>;
      const list = await activity.list(session.accountId, workspaceId, {
        ...(query.status ? { status: query.status as never } : {}),
        ...(query.applicationId ? { applicationId: query.applicationId } : {}),
        ...(query.candidateId ? { candidateId: query.candidateId } : {}),
        ...(query.cursor ? { cursor: query.cursor } : {}),
        ...(query.limit ? { limit: Number(query.limit) } : {}),
      });
      if (!list.ok)
        return reply.code(STATUS[list.error.code]).send(errorBody(list.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        items: list.value.items.map(activityBody),
        nextCursor: list.value.nextCursor,
        pagination: { limit: 100, total: list.value.total },
      });
    });

    app.get('/console/v1/workspaces/:workspaceId/activity/:requestId', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId, requestId } = request.params as {
        workspaceId: string;
        requestId: string;
      };
      const detail = await activity.detail(session.accountId, workspaceId, requestId);
      if (!detail.ok)
        return reply.code(STATUS[detail.error.code]).send(errorBody(detail.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        item: activityBody(detail.value.item),
        attempts: detail.value.attempts.map((attempt) => ({
          attemptId: attempt.attemptId,
          candidateId: attempt.candidateId,
          status: attempt.status,
          startedAt: attempt.startedAt.toISOString(),
          certainty: attempt.certainty,
        })),
        reasonCodes: detail.value.reasonCodes,
        costCertainty: detail.value.costCertainty,
        currency: detail.value.currency,
        estimatedCostMinor: detail.value.estimatedCostMinor,
        confirmedCostMinor: detail.value.confirmedCostMinor,
      });
    });
  }

  if (deps.usage) {
    const usage = deps.usage;

    app.get('/console/v1/workspaces/:workspaceId/usage', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const query = request.query as Record<string, string | undefined>;
      const from = query.from === undefined ? undefined : new Date(query.from);
      const to = query.to === undefined ? undefined : new Date(query.to);
      if ((from && Number.isNaN(from.getTime())) || (to && Number.isNaN(to.getTime()))) {
        return reply.code(400).send(
          errorBody(
            {
              code: 'INVALID_REQUEST',
              message: 'from/to must be ISO timestamps',
              retryable: false,
            },
            request.id,
          ),
        );
      }
      const summary = await usage.summary(session.accountId, workspaceId, {
        ...(from === undefined ? {} : { from }),
        ...(to === undefined ? {} : { to }),
        ...(query.timezone === undefined ? {} : { timezone: query.timezone }),
        ...(query.dimension === undefined ? {} : { dimension: query.dimension as never }),
        ...(query.applicationId === undefined ? {} : { applicationId: query.applicationId }),
      });
      if (!summary.ok)
        return reply.code(STATUS[summary.error.code]).send(errorBody(summary.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        ...summary.value,
        from: summary.value.from.toISOString(),
        to: summary.value.to.toISOString(),
      });
    });

    app.get('/console/v1/workspaces/:workspaceId/limits', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const list = await usage.listLimits(session.accountId, workspaceId);
      if (!list.ok)
        return reply.code(STATUS[list.error.code]).send(errorBody(list.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({ limits: list.value });
    });

    app.patch('/console/v1/workspaces/:workspaceId/limits', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as {
        limitId?: unknown;
        amountMinor?: unknown;
        enabled?: unknown;
      };
      if (typeof body.limitId !== 'string') {
        return reply
          .code(400)
          .send(
            errorBody(
              { code: 'INVALID_REQUEST', message: 'limitId is required', retryable: false },
              request.id,
            ),
          );
      }
      const updated = await usage.updateLimit(session.accountId, workspaceId, {
        limitId: body.limitId,
        ...('amountMinor' in body
          ? { amountMinor: body.amountMinor === null ? null : String(body.amountMinor) }
          : {}),
        ...(typeof body.enabled === 'boolean' ? { enabled: body.enabled } : {}),
      });
      if (!updated.ok)
        return reply.code(STATUS[updated.error.code]).send(errorBody(updated.error, request.id));
      return reply.code(200).send(updated.value);
    });
  }

  if (deps.billing) {
    const billing = deps.billing;

    app.get('/console/v1/workspaces/:workspaceId/billing/plans', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await billing.listPlans(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(STATUS[result.error.code]).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });

    app.get('/console/v1/workspaces/:workspaceId/billing/history', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await billing.listPayments(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(STATUS[result.error.code]).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });

    app.post('/console/v1/workspaces/:workspaceId/billing/checkout', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as {
        planId?: unknown;
        topUpMinor?: unknown;
        currency?: unknown;
        scenario?: unknown;
        idempotencyKey?: unknown;
      };
      const result = await billing.checkout(session.accountId, workspaceId, {
        planId: body.planId === null || body.planId === undefined ? null : String(body.planId),
        topUpMinor:
          body.topUpMinor === null || body.topUpMinor === undefined
            ? null
            : String(body.topUpMinor),
        currency: typeof body.currency === 'string' ? body.currency : 'USD',
        scenario: body.scenario as never,
        idempotencyKey:
          typeof body.idempotencyKey === 'string' ? body.idempotencyKey : (request.id as string),
      });
      if (!result.ok)
        return reply.code(STATUS[result.error.code]).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(201).send(result.value);
    });
  }

  if (deps.readiness) {
    const readiness = deps.readiness;
    app.get('/console/v1/workspaces/:workspaceId/onboarding', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await readiness.onboarding(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(STATUS[result.error.code]).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });

    app.get('/console/v1/workspaces/:workspaceId/readiness', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await readiness.check(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(STATUS[result.error.code]).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        status: result.value.publicView.status,
        inferenceReady: result.value.inferenceReady,
        accountReady: result.value.publicView.accountReady,
        checkedAt: result.value.publicView.checkedAt.toISOString(),
        components: result.value.publicView.components,
      });
    });
  }

  if (deps.models) {
    const models = deps.models;
    /*
     * The model browser (FE039). Filtering, pagination and the tenant-safe projection
     * live in the catalog service; the route forwards only the documented filters, so an
     * unrecognised one cannot widen the result by being ignored.
     */
    app.get('/console/v1/workspaces/:workspaceId/models', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const query = (request.query ?? {}) as Record<string, string | undefined>;
      const result = await models.list({
        workspaceId,
        ...(query['availability'] === undefined ? {} : { availability: query['availability'] }),
        ...(query['provider'] === undefined ? {} : { provider: query['provider'] }),
      });
      if (!result.ok)
        return reply
          .code(statusForCode(result.error.code, 400))
          .send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });
  }

  if (deps.connections) {
    const connections = deps.connections;
    /*
     * Workspace-scoped BYOK connection metadata. The operator surface has its own route
     * under `/operator`; this one is reached with a session, and the injected service
     * authorises by membership and the `connection:read` permission rather than by
     * operator status. Metadata only: the projection never carries a secret value.
     */
    app.get('/console/v1/workspaces/:workspaceId/connections', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await connections.list({ accountId: session.accountId, workspaceId });
      if (!result.ok)
        return reply
          .code(statusForCode(result.error.code, 403))
          .send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({ connections: result.value });
    });
  }

  if (deps.tools) {
    const tools = deps.tools;
    const toolBody = (t: {
      toolId: string;
      workspaceId: string;
      applicationId: string | null;
      version: string;
      description: string;
      inputSchema: Record<string, unknown>;
      sideEffect: string;
      essential: boolean;
      bundle: string | null;
      createdAt: Date;
    }) => ({
      toolId: t.toolId,
      workspaceId: t.workspaceId,
      applicationId: t.applicationId,
      version: t.version,
      description: t.description,
      inputSchema: t.inputSchema,
      sideEffect: t.sideEffect,
      essential: t.essential,
      bundle: t.bundle,
      createdAt: t.createdAt.toISOString(),
    });

    app.get('/console/v1/workspaces/:workspaceId/tools', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const query = request.query as { applicationId?: string };
      const result = await tools.list(session.accountId, workspaceId, query.applicationId);
      if (!result.ok)
        return reply.code(STATUS[result.error.code]).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({ tools: result.value.map(toolBody) });
    });

    app.post('/console/v1/workspaces/:workspaceId/tools', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as Record<string, unknown>;
      const result = await tools.create(session.accountId, workspaceId, {
        toolId: String(body['toolId'] ?? ''),
        version: String(body['version'] ?? ''),
        description: String(body['description'] ?? ''),
        inputSchema: (body['inputSchema'] ?? {}) as Record<string, unknown>,
        sideEffect: (body['sideEffect'] ?? 'read') as never,
        essential: body['essential'] === true,
        bundle:
          body['bundle'] === undefined || body['bundle'] === null ? null : String(body['bundle']),
        applicationId:
          body['applicationId'] === undefined || body['applicationId'] === null
            ? null
            : String(body['applicationId']),
      });
      if (!result.ok)
        return reply.code(STATUS[result.error.code]).send(errorBody(result.error, request.id));
      return reply.code(201).send(toolBody(result.value));
    });
  }

  // --- Customer support (FE066) --------------------------------------------

  if (deps.support) {
    const support = deps.support;

    // A ticket for the customer: internal notes are already excluded by the
    // service, so this projection only shapes the transport.
    const ticketBody = (view: CustomerTicketView) => ({
      ticketId: view.ticketId,
      subject: view.subject,
      category: view.category,
      status: view.status,
      priority: view.priority,
      applicationId: view.applicationId,
      requestId: view.requestId,
      unread: view.unread,
      createdAt: view.createdAt,
      updatedAt: view.updatedAt,
      messages: view.messages,
      events: view.events,
    });

    app.get('/console/v1/workspaces/:workspaceId/support/tickets', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const query = request.query as Record<string, string | undefined>;
      const result = await support.listCustomerTickets(session.accountId, workspaceId, {
        ...(query['status'] ? { status: query['status'] } : {}),
        limit: Number(query['limit'] ?? 25),
        offset: Number(query['offset'] ?? 0),
      });
      if (!result.ok)
        return reply
          .code(
            result.error.code === 'FORBIDDEN'
              ? 403
              : STATUS[result.error.code as 'INVALID_REQUEST'],
          )
          .send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send({
        tickets: result.value.items.map(ticketBody),
        total: result.value.total,
      });
    });

    app.post('/console/v1/workspaces/:workspaceId/support/tickets', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as Record<string, unknown>;
      const idempotencyKey =
        typeof request.headers['idempotency-key'] === 'string'
          ? request.headers['idempotency-key']
          : String(body['idempotencyKey'] ?? '');
      const result = await support.createTicket(session.accountId, workspaceId, {
        subject: String(body['subject'] ?? ''),
        category: String(body['category'] ?? ''),
        description: String(body['description'] ?? ''),
        ...(body['priority'] === undefined ? {} : { priority: String(body['priority']) }),
        applicationId:
          body['applicationId'] === undefined || body['applicationId'] === null
            ? null
            : String(body['applicationId']),
        requestId:
          body['requestId'] === undefined || body['requestId'] === null
            ? null
            : String(body['requestId']),
        idempotencyKey,
      });
      if (!result.ok)
        return reply
          .code(result.error.code === 'FORBIDDEN' ? 403 : 400)
          .send(errorBody(result.error, request.id));
      return reply.code(result.value.created ? 201 : 200).send(ticketBody(result.value.ticket));
    });

    app.get(
      '/console/v1/workspaces/:workspaceId/support/tickets/:ticketId',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        const { workspaceId, ticketId } = request.params as {
          workspaceId: string;
          ticketId: string;
        };
        const result = await support.getCustomerTicket(session.accountId, workspaceId, ticketId);
        if (!result.ok)
          return reply
            .code(result.error.code === 'FORBIDDEN' ? 403 : 404)
            .send(errorBody(result.error, request.id));
        reply.header('cache-control', 'no-store');
        return reply.code(200).send(ticketBody(result.value));
      },
    );

    app.post(
      '/console/v1/workspaces/:workspaceId/support/tickets/:ticketId/replies',
      async (request, reply) => {
        const session = await requireSession(request, reply);
        if (!session) return;
        if (!assertCsrf(request, reply, session.csrfToken)) return;
        const { workspaceId, ticketId } = request.params as {
          workspaceId: string;
          ticketId: string;
        };
        const body = (request.body ?? {}) as Record<string, unknown>;
        const idempotencyKey =
          typeof request.headers['idempotency-key'] === 'string'
            ? request.headers['idempotency-key']
            : String(body['idempotencyKey'] ?? '');
        const result = await support.customerReply(
          session.accountId,
          workspaceId,
          ticketId,
          String(body['body'] ?? ''),
          idempotencyKey,
        );
        if (!result.ok)
          return reply
            .code(
              result.error.code === 'FORBIDDEN'
                ? 403
                : result.error.code === 'NOT_FOUND'
                  ? 404
                  : result.error.code === 'CONFLICT'
                    ? 409
                    : 400,
            )
            .send(errorBody(result.error, request.id));
        return reply.code(201).send(ticketBody(result.value));
      },
    );
  }

  // --- Diagnostics (FE052) --------------------------------------------------

  app.get('/console/v1/diagnostics/bundle', async (request, reply) => {
    const session = await requireSession(request, reply);
    if (!session) return;
    // A redacted bundle for support. It is produced on request and never
    // uploaded anywhere: the operator the user sends it to decides what to do
    // with it. No secret, token, credential or prompt content is included.
    const bundle = {
      generatedAt: new Date().toISOString(),
      gatewayVersion: '0.0.0 pre-release',
      requestId: request.id,
      account: { accountId: session.accountId, emailVerified: session.account.emailVerified },
      workspaceCount: 0,
      readiness: null as unknown,
      exclusions: [
        'api_key_secrets',
        'provider_credentials',
        'session_tokens',
        'password_material',
        'prompt_content',
        'completion_content',
      ],
      note: 'Generated in your session. Not uploaded automatically. Review before sharing.',
    };
    if (deps.workspaces) {
      const list = await deps.workspaces.list(session.accountId);
      if (list.ok) bundle.workspaceCount = list.value.length;
    }
    // Readiness for the workspace named in the query, when one is given and the
    // caller is a member. It is the sanitized public view, never internal metrics.
    const query = request.query as Record<string, string | undefined>;
    const workspaceId = query['workspace'];
    if (deps.readiness && workspaceId !== undefined) {
      const readiness = await deps.readiness.check(session.accountId, workspaceId);
      if (readiness.ok) bundle.readiness = readiness.value.publicView;
    }
    reply.header('cache-control', 'no-store');
    reply.header('content-disposition', 'attachment; filename="heimdall-diagnostics.json"');
    return reply.code(200).send(bundle);
  });

  // --- Audit, retention, export and deletion (FE025) ------------------------

  if (deps.management) {
    const management = deps.management;
    const mapError = (code: string): number =>
      code === 'FORBIDDEN'
        ? 403
        : code === 'NOT_FOUND'
          ? 404
          : code === 'CONFLICT'
            ? 409
            : code === 'REAUTH_REQUIRED'
              ? 428
              : 400;

    app.get('/console/v1/workspaces/:workspaceId/audit', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const query = request.query as Record<string, string | undefined>;
      const result = await management.listAudit(session.accountId, workspaceId, {
        limit: Number(query['limit'] ?? 25),
        offset: Number(query['offset'] ?? 0),
      });
      if (!result.ok)
        return reply.code(mapError(result.error.code)).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });

    app.get('/console/v1/workspaces/:workspaceId/retention', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await management.getRetention(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(mapError(result.error.code)).send(errorBody(result.error, request.id));
      return reply.code(200).send(result.value);
    });

    app.post('/console/v1/workspaces/:workspaceId/retention', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as Record<string, unknown>;
      const result = await management.setRetention(session.accountId, workspaceId, {
        activityDays: body['activityDays'],
        auditDays: body['auditDays'],
      });
      if (!result.ok)
        return reply.code(mapError(result.error.code)).send(errorBody(result.error, request.id));
      return reply.code(200).send(result.value);
    });

    app.get('/console/v1/workspaces/:workspaceId/data/jobs', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await management.listJobs(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(mapError(result.error.code)).send(errorBody(result.error, request.id));
      reply.header('cache-control', 'no-store');
      return reply.code(200).send(result.value);
    });

    app.post('/console/v1/workspaces/:workspaceId/data/exports', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await management.requestExport(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(mapError(result.error.code)).send(errorBody(result.error, request.id));
      return reply.code(201).send(result.value);
    });

    app.post('/console/v1/workspaces/:workspaceId/data/deletion', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const body = (request.body ?? {}) as Record<string, unknown>;
      const result = await management.requestDeletion(
        session.accountId,
        workspaceId,
        typeof body['reason'] === 'string' ? body['reason'] : null,
      );
      if (!result.ok)
        return reply.code(mapError(result.error.code)).send(errorBody(result.error, request.id));
      return reply.code(202).send(result.value);
    });

    app.post('/console/v1/workspaces/:workspaceId/data/deletion/cancel', async (request, reply) => {
      const session = await requireSession(request, reply);
      if (!session) return;
      if (!assertCsrf(request, reply, session.csrfToken)) return;
      const { workspaceId } = request.params as { workspaceId: string };
      const result = await management.cancelClosure(session.accountId, workspaceId);
      if (!result.ok)
        return reply.code(mapError(result.error.code)).send(errorBody(result.error, request.id));
      return reply.code(200).send(result.value);
    });
  }
}
