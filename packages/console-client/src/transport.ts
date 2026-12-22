// Browser-safe console transport (FE012). Session cookies only: this client
// never stores an API key or token (no localStorage/sessionStorage), never
// caches secrets, and never auto-retries a mutation or live inference.
import { ConsoleClientError, parseConsoleError, type ConsoleResult } from './errors.js';

export interface TransportOptions {
  /** Same-origin by default. A cross-origin base must be an approved console origin. */
  readonly baseUrl?: string;
  readonly fetch?: typeof globalThis.fetch;
  readonly defaultTimeoutMs?: number;
  /** Session cookies; must be 'include' for the browser console. */
  readonly credentials?: RequestCredentials;
  /** Called once per session-expiry failure so the app can route to sign-in. */
  readonly onSessionExpired?: (error: ConsoleClientError) => void;
  readonly generateRequestId?: () => string;
}

export interface RequestSpec {
  readonly method: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  readonly path: string;
  readonly body?: unknown;
  readonly query?: Readonly<Record<string, string | number | boolean | undefined | null>>;
  readonly signal?: AbortSignal;
  readonly timeoutMs?: number;
  readonly headers?: Readonly<Record<string, string>>;
  /** Idempotency key for retry-safe creations. */
  readonly idempotencyKey?: string;
}

function defaultRequestId(): string {
  const c = globalThis.crypto;
  if (c && 'randomUUID' in c) return (c as Crypto).randomUUID();
  return `req_${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;
}

export class ConsoleTransport {
  private readonly baseUrl: string;
  private readonly fetchImpl: typeof globalThis.fetch;
  private readonly defaultTimeoutMs: number;
  private readonly credentials: RequestCredentials;
  private readonly onSessionExpired: ((error: ConsoleClientError) => void) | undefined;
  private readonly generateRequestId: () => string;

  constructor(options: TransportOptions = {}) {
    this.baseUrl = (options.baseUrl ?? '').replace(/\/$/, '');
    this.fetchImpl = options.fetch ?? globalThis.fetch.bind(globalThis);
    this.defaultTimeoutMs = options.defaultTimeoutMs ?? 20000;
    this.credentials = options.credentials ?? 'include';
    this.onSessionExpired = options.onSessionExpired;
    this.generateRequestId = options.generateRequestId ?? defaultRequestId;
  }

  private url(spec: RequestSpec): string {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(spec.query ?? {})) {
      if (value === undefined || value === null) continue;
      params.set(key, String(value));
    }
    const qs = params.toString();
    return `${this.baseUrl}${spec.path}${qs ? `?${qs}` : ''}`;
  }

  async send<T>(spec: RequestSpec): Promise<ConsoleResult<T>> {
    const clientRequestId = this.generateRequestId();
    const timeoutMs = spec.timeoutMs ?? this.defaultTimeoutMs;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(new Error('timeout')), timeoutMs);
    if (spec.signal) {
      if (spec.signal.aborted) controller.abort(spec.signal.reason);
      else
        spec.signal.addEventListener('abort', () => controller.abort(spec.signal!.reason), {
          once: true,
        });
    }

    const headers: Record<string, string> = {
      accept: 'application/json',
      'x-request-id': clientRequestId,
      ...spec.headers,
    };
    if (spec.idempotencyKey) headers['idempotency-key'] = spec.idempotencyKey;
    let body: string | undefined;
    if (spec.body !== undefined) {
      body = JSON.stringify(spec.body);
      headers['content-type'] = 'application/json';
    }

    let response: Response;
    try {
      response = await this.fetchImpl(this.url(spec), {
        method: spec.method,
        headers,
        credentials: this.credentials,
        signal: controller.signal,
        ...(body === undefined ? {} : { body }),
      });
    } catch (cause) {
      clearTimeout(timer);
      const aborted = controller.signal.aborted;
      const error = new ConsoleClientError(
        {
          code: 'INTERNAL',
          message: aborted ? 'Request cancelled or timed out' : 'Network error',
          requestId: clientRequestId,
          retryable: !aborted,
        },
        0,
      );
      return { ok: false, error };
    }
    clearTimeout(timer);

    const requestId = response.headers.get('x-request-id') ?? clientRequestId;
    const simulated = response.headers.get('x-heimdall-simulated') === 'true';

    if (!response.ok) {
      const parsed = await response.json().catch(() => undefined);
      const raw = parseConsoleError(parsed, response.status);
      const error = new ConsoleClientError({ ...raw, requestId }, response.status, simulated);
      if (error.requiresSignIn) this.onSessionExpired?.(error);
      return { ok: false, error };
    }

    let value: T;
    if (response.status === 204) {
      value = undefined as T;
    } else {
      value = (await response.json().catch(() => undefined)) as T;
    }
    return { ok: true, value, requestId, simulated };
  }
}
