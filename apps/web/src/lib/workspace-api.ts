import { cookies, headers } from 'next/headers';

export { dollars } from './workspace-words';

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
  /** Only sent by a server that counts the workspace's own provider keys apart. */
  readonly own_key?: {
    readonly limit: string | null;
    readonly held: string;
    readonly spent: string;
    readonly remaining: string | null;
  };
  readonly requests_per_minute: number;
  readonly concurrent_requests: number;
}
export interface Key {
  readonly id: string;
  readonly name: string;
  readonly ending: string;
  readonly status: 'active' | 'paused' | 'expired' | 'revoked';
  readonly environment: boolean;
  readonly created_by: string | null;
  readonly created_at: string;
  readonly expires_at: string | null;
  readonly last_used_at: string | null;
  readonly revoked_at: string | null;
  readonly old_key_works_until: string | null;
  readonly access: 'call' | 'read' | 'full';
  readonly models: readonly string[];
  /** Providers or provider groups this key may use. Added by Task 3. */
  readonly connection_targets?: readonly ConnectionTarget[];
  /** `only` when the key narrows to its targets; `inherit` otherwise. */
  readonly connection_mode?: 'only' | 'inherit';
  readonly limit: string | null;
  readonly limit_period: 'day' | 'week' | 'month' | null;
  /** Since the limit last started again. */
  readonly spent: string;
  readonly held: string;
  readonly requests_per_minute: number | null;
}
export interface KeyEvent {
  readonly at: string;
  readonly what: 'created' | 'changed' | 'replaced' | 'revoked';
  readonly by: string | null;
  readonly key: string;
  readonly detail: Readonly<Record<string, unknown>>;
}
/** One request in the log. It never holds what was asked or answered. */
export interface LoggedRequest {
  readonly request_id: string;
  readonly created_at: string;
  readonly seconds: number | null;
  readonly key: { readonly id: string; readonly name: string; readonly ending: string } | null;
  readonly api: string;
  readonly state: RequestState;
  readonly error: string | null;
  readonly requested_model: string;
  readonly model: string | null;
  readonly tries: number;
  readonly reason: string | null;
  readonly task: string | null;
  readonly input_tokens: number | null;
  readonly output_tokens: number | null;
  readonly cost: string | null;
  readonly reading_cost: string | null;
}
export const REQUEST_STATES = ['succeeded', 'running', 'failed', 'cancelled', 'unknown'] as const;
export type RequestState = (typeof REQUEST_STATES)[number];
export interface Receipt {
  readonly request_id: string;
  readonly requested_model: string;
  readonly api: string;
  readonly state: RequestState;
  readonly error: string | null;
  readonly created_at: string;
  readonly finished_at: string | null;
  readonly cost: string | null;
  readonly result: string;
  readonly decision: Readonly<Record<string, unknown>> | null;
  readonly attempts: readonly {
    readonly model: string;
    readonly served_model: string | null;
    readonly state: string;
    readonly held: string;
    readonly cost: string | null;
    readonly input_tokens: number | null;
    readonly output_tokens: number | null;
    readonly cache_read_tokens: number | null;
    /** All null for calls recorded before connections were noted. */
    readonly connection_id?: string | null;
    readonly connection_provider?: string | null;
    readonly connection_fallback?: boolean;
    /** Plain words from the server. */
    readonly why?: string | null;
    readonly fallback_why?: string | null;
  }[];
}
/** A model as the server lists it, 50 at a time. */
export interface Model {
  readonly id: string;
  readonly name: string;
  readonly maker: string;
  readonly released: string | null;
  /** Null, like the other price and the context, only while details are pending. */
  readonly input_usd_per_million: number | null;
  readonly output_usd_per_million: number | null;
  readonly context_tokens: number | null;
  readonly can: readonly ('tools' | 'images' | 'files' | 'free')[];
  /** First seen at a provider in the last 14 days. */
  readonly new?: boolean;
  /** No test results yet, so its standing is a guess from its family. */
  readonly estimated?: boolean;
  /** Its price or a limit is unknown, so it cannot be used or picked. */
  readonly pending?: boolean;
}
export interface ModelPage {
  readonly models: readonly Model[];
  readonly total: number;
  readonly next: number | null;
}
/** A provider or static provider group named by a connection policy. */
export interface ConnectionTarget {
  readonly kind: 'provider' | 'provider_group';
  readonly id: string;
}
export type ConnectionMode = 'any' | 'prefer' | 'only';
/** A provider group, such as OpenCode Go and OpenCode Zen together. */
export interface ProviderGroup {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly providers: readonly string[];
}
/** A selectable target from the routing or key options endpoints. */
export interface ConnectionTargetChoice extends ConnectionTarget {
  readonly name?: string;
  readonly description?: string;
  readonly providers?: readonly string[];
  readonly paid_by?: 'plan' | 'use';
  readonly formats?: readonly string[];
}
/** The shared tree shape returned by `/v1/catalog/tree` and the options endpoints. */
export interface CatalogTree {
  readonly makers: readonly {
    readonly id: string;
    readonly name: string;
    readonly leaf_ids: readonly string[];
    readonly families: readonly {
      readonly id: string;
      readonly name: string;
      readonly maker: string;
      readonly leaf_ids: readonly string[];
      readonly models: readonly {
        readonly id: string;
        readonly model_id: string;
        readonly name: string;
        readonly maker: string;
        readonly family: string;
        readonly variant: string | null;
        readonly new?: boolean;
        readonly estimated?: boolean;
      }[];
    }[];
  }[];
  readonly leaf_ids: readonly string[];
  readonly warnings: readonly unknown[];
}
/** What the workspace chose for routing. `version` guards against two people saving at once. */
export interface Routing {
  readonly setting: string;
  readonly models: readonly string[];
  readonly blocked: readonly string[];
  readonly no_training: boolean;
  readonly version: string | null;
  readonly models_left: number;
  readonly no_longer_available?: readonly string[];
  readonly warnings: readonly { readonly code: string; readonly message: string }[];
  readonly model_mode?: 'auto' | 'only' | 'pinned';
  readonly pinned_model?: string | null;
  readonly connection_mode?: ConnectionMode;
  readonly connection_targets?: readonly ConnectionTarget[];
}
/** The options returned by `GET /v1/workspaces/{id}/routing/options`. */
export interface RoutingOptions extends Routing {
  readonly workspace: string;
  readonly leaf_ids: readonly string[];
  readonly allowed_models: readonly string[];
  readonly tree: CatalogTree;
  readonly allowed_connection_providers: readonly string[] | null;
  readonly provider_groups: readonly ProviderGroup[];
  readonly available_connection_targets: readonly ConnectionTargetChoice[];
}
interface Used {
  readonly requests: number;
  readonly failed: number;
  readonly cost: string;
  readonly input_tokens: number;
  readonly output_tokens: number;
}
/** What was used over a time, for each hour, day or month and for each model, key or person. */
export interface Usage {
  readonly step: 'hour' | 'day' | 'month';
  readonly total: Used;
  readonly steps: readonly (Used & { readonly at: string })[];
  readonly groups: readonly (Used & {
    readonly id: string | null;
    readonly name: string | null;
    /** Sent for every split. */
    readonly fallback_requests?: number;
    /** Only when split by connection. */
    readonly fallback_why?: string | null;
  })[];
  readonly groups_left_out: number;
}
export interface People {
  readonly members: readonly { readonly id: string; readonly email: string; readonly role: Role }[];
  readonly invited: readonly {
    readonly email: string;
    readonly role: Role;
    readonly expires_at: string;
  }[];
}
/** How a provider account is paid for: by a plan, or by what is used. */
export type PaidBy = 'plan' | 'use';
/** How the last reading of a connection's own model list went. */
export interface ModelListState {
  readonly last_read: string | null;
  readonly error:
    | 'key_refused'
    | 'unreachable'
    | 'bad_reply'
    | 'too_large'
    | 'key_unreadable'
    | null;
  readonly out_of_date: boolean;
}
/** A provider account connected to a workspace. The key itself is never returned. */
export interface Connection {
  /** Models the provider refused for this key, not offered until `retry_at`. */
  readonly not_offered?: readonly { readonly model: string; readonly retry_at: string }[];
  /** Null or absent when this account's own model list has never been tried. */
  readonly model_list?: ModelListState | null;
  /** Models turned off on this connection. */
  readonly models_off?: readonly string[];
  readonly id: string;
  readonly provider: string;
  readonly provider_name: string;
  readonly description: string;
  readonly paid_by: PaidBy;
  readonly label: string;
  readonly ending: string;
  readonly auto_switch: boolean;
  readonly enabled: boolean;
  readonly created_at: string;
}
/** A provider this server can connect. */
export interface ConnectionProvider {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly paid_by: PaidBy;
  readonly formats: readonly string[];
}
export interface ConnectionsData {
  readonly connections: readonly Connection[];
  readonly providers: readonly ConnectionProvider[];
  readonly provider_groups?: readonly ProviderGroup[];
  readonly available: boolean;
}
/** One limit window of a provider plan, such as a rolling 5-hour or monthly window. */
export interface PlanUsageWindow {
  readonly name: string;
  readonly key: string;
  readonly used: string | null;
  readonly remaining: string | null;
  readonly limit: string | null;
  readonly unit: string;
  readonly renews_at: string | null;
  readonly resets_at: string | null;
  readonly status: string;
  readonly percent: string | null;
}
/** The latest known plan usage for one connection. A missing time is null, never a guess. */
export interface PlanUsageSnapshot {
  readonly connection_id: string | null;
  readonly provider: string;
  readonly state: 'ok' | 'limited' | 'exhausted' | 'unknown' | string;
  readonly limit_reached: boolean;
  readonly observed_at: string | null;
  readonly renews_at: string | null;
  readonly resets_at: string | null;
  readonly next_check_at: string | null;
  readonly attempts: number;
  readonly plan: string | null;
  readonly source: string;
  readonly windows: readonly PlanUsageWindow[];
  readonly error: string | null;
  readonly detail: string | null;
  readonly code: string | null;
  readonly kind: string | null;
  readonly used: string | null;
  readonly remaining: string | null;
  readonly limit: string | null;
  /** When the plan was first seen used up; null without proof. */
  readonly ran_out_at?: string | null;
}
/** A connection with the plan usage the server has for it, if any. */
export interface ConnectionWithUsage extends Connection {
  readonly supported?: boolean;
  readonly usage?: PlanUsageSnapshot | null;
}
export interface ConnectionsUsageData {
  readonly connections: readonly (Connection & {
    readonly supported: boolean;
    readonly usage: PlanUsageSnapshot;
  })[];
}

/** The connections of one workspace, and the providers this server can connect. */
export async function getConnections(workspaceId: string): Promise<Result<ConnectionsData>> {
  return api<ConnectionsData>(`/v1/workspaces/${encodeURIComponent(workspaceId)}/connections`);
}

/** Plan usage and renewal for each connection. Any member may read it. */
export async function getConnectionsUsage(
  workspaceId: string,
): Promise<Result<ConnectionsUsageData>> {
  return api<ConnectionsUsageData>(
    `/v1/workspaces/${encodeURIComponent(workspaceId)}/connections/usage`,
  );
}

export type Result<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly status: number; readonly message: string };

const SIGNED_OUT =
  'You are signed out. Sign in again in another tab, then try again here. What you typed is kept.';

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<Result<T>> {
  const cookie = (await cookies())
    .getAll()
    .filter(({ name }) => LOGIN_COOKIES.includes(name))
    .map(({ name, value }) => `${name}=${value}`)
    .join('; ');
  if (!cookie) return { ok: false, status: 401, message: SIGNED_OUT };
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
    if (reply.status === 401) return { ok: false, status: 401, message: SIGNED_OUT };
    const message = (data as { error?: { message?: string } } | null)?.error?.message;
    return { ok: false, status: reply.status, message: message ?? 'Something went wrong.' };
  } catch {
    return { ok: false, status: 0, message: 'Heimdall is not answering. Try again soon.' };
  }
}

/** Whether the server is up. */
export async function serverAnswers(): Promise<boolean> {
  try {
    const reply = await fetch(`${API}/healthz`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(3000),
    });
    return reply.ok;
  } catch {
    return false;
  }
}

/** What the sign-in page can offer. Null when the server does not answer. */
export async function signInOptions(): Promise<{ google: boolean; sign_up: boolean } | null> {
  try {
    const reply = await fetch(`${API}/auth/options`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(5000),
    });
    return reply.ok ? ((await reply.json()) as { google: boolean; sign_up: boolean }) : null;
  } catch {
    return null;
  }
}

/** The address agents send requests to, or null when only the person running the server knows. */
export function agentAddress(): string | null {
  const set = process.env['HEIMDALL_AGENT_URL'];
  if (set) return set.replace(/\/+$/, '');
  // On one computer, the address this site uses works for agents too.
  return /^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(API) ? API.replace(/\/+$/, '') : null;
}
