import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';

/**
 * Operator session access (FE072). A SEPARATE permission domain from the customer
 * console: the browser cookie is the same, but the gateway decides operator
 * authority from configured account ids. This adapter only forwards the cookie and
 * never caches an authority decision.
 */
const DEFAULT_API_BASE = process.env['HEIMDALL_CONSOLE_API_URL'] ?? 'http://127.0.0.1:8080';

export interface OperatorSession {
  readonly cookieHeader: string;
  readonly csrfToken: string;
  readonly email: string;
}

async function readCookieHeader(): Promise<string> {
  const store = await cookies();
  return store
    .getAll()
    .map((cookie) => `${cookie.name}=${cookie.value}`)
    .join('; ');
}

type OperatorAccess =
  | { state: 'authorized'; session: OperatorSession }
  | { state: 'unauthenticated' | 'forbidden' | 'unavailable' };

export async function getOperatorAccess(): Promise<OperatorAccess> {
  const cookieHeader = await readCookieHeader();
  if (cookieHeader.length === 0) return { state: 'unauthenticated' };
  try {
    const session = await fetch(`${DEFAULT_API_BASE}/console/v1/session`, {
      headers: { cookie: cookieHeader, accept: 'application/json' },
      cache: 'no-store',
    });
    if (!session.ok) return { state: session.status === 401 ? 'unauthenticated' : 'unavailable' };
    const context = (await session.json()) as { email?: string; csrfToken?: string };
    // Confirm operator authority with the gateway before rendering any operator UI:
    // a non-operator is bounced, so the console is never merely hidden by CSS.
    const probe = await fetch(`${DEFAULT_API_BASE}/console/v1/operator/overview`, {
      headers: { cookie: cookieHeader, accept: 'application/json' },
      cache: 'no-store',
    });
    if (!probe.ok)
      return {
        state:
          probe.status === 401
            ? 'unauthenticated'
            : probe.status === 403
              ? 'forbidden'
              : 'unavailable',
      };
    return {
      state: 'authorized',
      session: {
        cookieHeader,
        csrfToken: context.csrfToken ?? '',
        email: context.email ?? 'operator',
      },
    };
  } catch {
    return { state: 'unavailable' };
  }
}

export async function getOperatorSession(): Promise<OperatorSession | null> {
  const access = await getOperatorAccess();
  if (access.state === 'authorized') return access.session;
  if (access.state === 'unauthenticated') return null;
  // The explanation is outside the protected layout. No operator data is rendered.
  redirect(`/platform-access?reason=${access.state}`);
}

export async function requireOperator(): Promise<OperatorSession> {
  const session = await getOperatorSession();
  if (!session) redirect('/signin?returnTo=/admin');
  return session;
}

export async function operatorApi<T>(
  path: string,
  init: { method?: string; body?: unknown; session: OperatorSession },
): Promise<{ ok: true; value: T } | { ok: false; status: number; message: string }> {
  const headers: Record<string, string> = {
    cookie: init.session.cookieHeader,
    accept: 'application/json',
    'x-csrf-token': init.session.csrfToken,
  };
  if (init.body !== undefined) headers['content-type'] = 'application/json';
  try {
    const response = await fetch(`${DEFAULT_API_BASE}${path}`, {
      method: init.method ?? 'GET',
      headers,
      ...(init.body === undefined ? {} : { body: JSON.stringify(init.body) }),
      cache: 'no-store',
    });
    if (!response.ok) {
      const parsed = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
      return {
        ok: false,
        status: response.status,
        message: parsed.error?.message ?? `HTTP ${response.status}`,
      };
    }
    return { ok: true, value: (await response.json()) as T };
  } catch {
    return { ok: false, status: 0, message: 'The gateway is unreachable.' };
  }
}
