import { cookies } from 'next/headers';
import type { SessionContext } from '@heimdall/console-contracts';

/**
 * Console session access (FE035).
 *
 * The web app is a thin presentation adapter: it forwards the browser's session
 * cookie to the gateway console API and never stores credentials itself. There is
 * no server-side session mirror and no bearer key in the browser — the cookie is
 * HttpOnly and only the gateway can verify it.
 */
const DEFAULT_API_BASE = process.env['HEIMDALL_CONSOLE_API_URL'] ?? 'http://127.0.0.1:8080';

export interface ConsoleSession {
  readonly context: SessionContext;
  /** The cookie header to forward on subsequent `/console/v1` calls. */
  readonly cookieHeader: string;
}

async function readCookieHeader(): Promise<string> {
  const store = await cookies();
  return store
    .getAll()
    .map((cookie) => `${cookie.name}=${cookie.value}`)
    .join('; ');
}

/** Resolve the current session, or `null` when unauthenticated/expired. */
export async function getConsoleSession(): Promise<ConsoleSession | null> {
  const cookieHeader = await readCookieHeader();
  if (cookieHeader.length === 0) return null;
  try {
    const response = await fetch(`${DEFAULT_API_BASE}/console/v1/session`, {
      headers: { cookie: cookieHeader, accept: 'application/json' },
      cache: 'no-store',
    });
    if (!response.ok) return null;
    const context = (await response.json()) as SessionContext;
    return { context, cookieHeader };
  } catch {
    // An unreachable gateway is "no session", not a fabricated one.
    return null;
  }
}

/** Fetch a console API resource with the caller's session cookie. */
export async function consoleApi<T>(
  path: string,
  init: { method?: string; body?: unknown; cookieHeader: string; csrfToken?: string },
): Promise<{ ok: true; value: T } | { ok: false; status: number; message: string }> {
  const headers: Record<string, string> = {
    cookie: init.cookieHeader,
    accept: 'application/json',
  };
  if (init.body !== undefined) headers['content-type'] = 'application/json';
  if (init.csrfToken) headers['x-csrf-token'] = init.csrfToken;
  try {
    const response = await fetch(`${DEFAULT_API_BASE}${path}`, {
      method: init.method ?? 'GET',
      headers,
      ...(init.body === undefined ? {} : { body: JSON.stringify(init.body) }),
      cache: 'no-store',
    });
    if (!response.ok) {
      const parsed = (await response.json().catch(() => ({}))) as {
        error?: { message?: string };
      };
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
