import { cookies, headers } from 'next/headers';

/**
 * Server-side access to the Python API for the `/workspaces` pages.
 *
 * The browser's sign-in cookie is passed on; nothing is stored here. The API decides what a
 * person may do, so hiding a control on a page is a convenience and never the protection.
 */
const API = process.env['HEIMDALL_API_URL'] ?? 'http://127.0.0.1:8080';
const LOGIN_COOKIES = ['__Host-heimdall', 'heimdall'];

export type Role = 'owner' | 'admin' | 'developer' | 'viewer';
export const ROLES: readonly Role[] = ['viewer', 'developer', 'admin', 'owner'];

export interface Me {
  readonly id: string;
  readonly email: string;
  readonly workspaces: readonly {
    readonly id: string;
    readonly name: string;
    readonly status: string;
    readonly role: Role;
  }[];
}
export interface Workspace {
  readonly id: string;
  readonly name: string;
  readonly status: 'active' | 'suspended';
  readonly role: Role;
  readonly cap: string;
  readonly held: string;
  readonly spent: string;
  readonly requests_per_minute: number;
  readonly concurrent_requests: number;
}
export interface Key {
  readonly id: string;
  readonly name: string;
  readonly ending: string;
  readonly environment: boolean;
  readonly created_at: string;
  readonly expires_at: string | null;
  readonly last_used_at: string | null;
  readonly revoked_at: string | null;
}
/** What the workspace chose for routing. `version` guards against two people saving at once. */
export interface Routing {
  readonly setting: string;
  readonly models: readonly string[];
  readonly blocked: readonly string[];
  readonly no_training: boolean;
  readonly version: string | null;
}
export interface People {
  readonly members: readonly { readonly id: string; readonly email: string; readonly role: Role }[];
  readonly invited: readonly {
    readonly email: string;
    readonly role: Role;
    readonly expires_at: string;
  }[];
}

export type Result<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly status: number; readonly message: string };

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<Result<T>> {
  const cookie = (await cookies())
    .getAll()
    .filter(({ name }) => LOGIN_COOKIES.includes(name))
    .map(({ name, value }) => `${name}=${value}`)
    .join('; ');
  if (!cookie) return { ok: false, status: 401, message: 'Please sign in.' };
  const sent: Record<string, string> = { cookie, accept: 'application/json' };
  // The API accepts changes only from this site, so the browser's own origin is passed on.
  const origin = (await headers()).get('origin');
  if (origin) sent['origin'] = origin;
  if (body !== undefined) sent['content-type'] = 'application/json';
  try {
    const reply = await fetch(`${API}${path}`, {
      method,
      headers: sent,
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      cache: 'no-store',
      signal: AbortSignal.timeout(30_000),
    });
    const text = await reply.text();
    const data: unknown = text ? JSON.parse(text) : null;
    if (reply.ok) return { ok: true, value: data as T };
    const message = (data as { error?: { message?: string } } | null)?.error?.message;
    return { ok: false, status: reply.status, message: message ?? 'Something went wrong.' };
  } catch {
    return { ok: false, status: 0, message: 'Heimdall is not answering. Try again soon.' };
  }
}

/** `1.500000000` as `$1.50`, keeping any smaller amounts that matter. */
export function dollars(amount: string): string {
  const [whole = '0', fraction = ''] = amount.split('.');
  return `$${whole}.${fraction.replace(/0+$/, '').padEnd(2, '0')}`;
}
