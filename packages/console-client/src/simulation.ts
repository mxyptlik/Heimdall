// Fixture fetch and the visible simulation flag (FE012). A simulated client can
// only be created with an explicit `enabled: true`; it stamps every response
// with `x-heimdall-simulated: true` so no consumer can mistake it for live data.
import {
  activityDetailFixture,
  activityFixture,
  applicationsFixture,
  auditFixture,
  connectionsFixture,
  demoPaymentsFixture,
  demoPlansFixture,
  flagsFixture,
  keysFixture,
  limitsFixture,
  membersFixture,
  modelsFixture,
  policiesFixture,
  profileFixture,
  sessionFixture,
  toolsFixture,
  usageFixture,
  workspacesFixture,
} from './fixtures.js';

export interface FixtureRoute {
  readonly method: string;
  /** Exact path or a RegExp matched against the pathname. */
  readonly path: string | RegExp;
  readonly status?: number;
  readonly body?: unknown;
  readonly headers?: Readonly<Record<string, string>>;
}

export interface FixtureFetchOptions {
  /** Must be exactly `true`. Passing anything else throws (no silent mocks). */
  readonly enabled: boolean;
  readonly routes?: readonly FixtureRoute[];
  readonly onRequest?: (method: string, url: string) => void;
}

export class SimulationNotAllowedError extends Error {
  constructor() {
    super(
      'Fixture fetch requires explicit enabled:true. Simulation must be opted into at build time and shown to the user.',
    );
    this.name = 'SimulationNotAllowedError';
  }
}

function matches(route: FixtureRoute, method: string, pathname: string): boolean {
  if (route.method.toUpperCase() !== method.toUpperCase()) return false;
  return typeof route.path === 'string' ? route.path === pathname : route.path.test(pathname);
}

/** Default read-only routes covering every console surface with fixture data. */
export function defaultFixtureRoutes(): FixtureRoute[] {
  return [
    { method: 'GET', path: '/console/v1/session', body: sessionFixture },
    { method: 'GET', path: '/console/v1/profile', body: profileFixture },
    { method: 'GET', path: '/console/v1/workspaces', body: workspacesFixture },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+$'),
      body: workspacesFixture.workspaces[0],
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/members$'),
      body: membersFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/applications$'),
      body: applicationsFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/applications/[^/]+/keys$'),
      body: keysFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/policies$'),
      body: policiesFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/models$'),
      body: modelsFixture,
    },
    { method: 'GET', path: new RegExp('^/console/v1/workspaces/[^/]+/tools$'), body: toolsFixture },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/activity$'),
      body: activityFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/activity/[^/]+$'),
      body: activityDetailFixture,
    },
    { method: 'GET', path: new RegExp('^/console/v1/workspaces/[^/]+/usage$'), body: usageFixture },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/limits$'),
      body: limitsFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/connections$'),
      body: connectionsFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/billing/plans$'),
      body: demoPlansFixture,
    },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/billing/history$'),
      body: demoPaymentsFixture,
    },
    { method: 'GET', path: new RegExp('^/console/v1/workspaces/[^/]+/audit$'), body: auditFixture },
    {
      method: 'GET',
      path: new RegExp('^/console/v1/workspaces/[^/]+/feature-flags$'),
      body: flagsFixture,
    },
  ];
}

export function createFixtureFetch(options: FixtureFetchOptions): typeof globalThis.fetch {
  if (options.enabled !== true) throw new SimulationNotAllowedError();
  const routes = options.routes ?? defaultFixtureRoutes();
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url =
      typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const method = init?.method ?? 'GET';
    const pathname = new URL(url, 'http://localhost').pathname;
    options.onRequest?.(method, url);
    const route = routes.find((r) => matches(r, method, pathname));
    const headers = new Headers({
      'content-type': 'application/json',
      'x-heimdall-simulated': 'true',
      'x-request-id': 'req_simulated0001',
      ...(route?.headers ?? {}),
    });
    if (!route) {
      return new Response(
        JSON.stringify({
          error: {
            code: 'NOT_FOUND',
            message: `no fixture for ${method} ${pathname}`,
            requestId: 'req_simulated0001',
            retryable: false,
          },
        }),
        { status: 404, headers },
      );
    }
    return new Response(route.body === undefined ? null : JSON.stringify(route.body), {
      status: route.status ?? 200,
      headers,
    });
  }) as typeof globalThis.fetch;
}

/** A forbidden/error scenario helper for UI-state fixtures. */
export function errorRoute(
  method: string,
  path: string | RegExp,
  code: string,
  status: number,
): FixtureRoute {
  return {
    method,
    path,
    status,
    body: {
      error: {
        code,
        message: `Simulated ${code}`,
        requestId: 'req_simulated0001',
        retryable: status >= 500,
      },
    },
  };
}
