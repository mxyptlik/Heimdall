import { describe, expect, it, vi } from 'vitest';
import { ConsoleClient } from '../src/client.js';

function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'content-type': 'application/json', 'x-request-id': 'srv_req_1' },
    ...init,
  });
}

function client(fetchImpl: typeof globalThis.fetch, onSessionExpired?: () => void): ConsoleClient {
  return new ConsoleClient({ fetch: fetchImpl, ...(onSessionExpired ? { onSessionExpired } : {}) });
}

describe('console transport', () => {
  it('returns a typed success with the server request id', async () => {
    const fetch = vi.fn(async () =>
      jsonResponse({ ok: true }),
    ) as unknown as typeof globalThis.fetch;
    const result = await client(fetch).getProfile();
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.requestId).toBe('srv_req_1');
    expect(result.simulated).toBe(false);
  });

  it('sends session cookies and never a bearer key', async () => {
    const calls: RequestInit[] = [];
    const fetch = vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) => {
      calls.push(init ?? {});
      return jsonResponse({});
    }) as unknown as typeof globalThis.fetch;
    await client(fetch).getSession();
    expect(calls[0]?.credentials).toBe('include');
    const headers = new Headers(calls[0]?.headers);
    expect(headers.has('authorization')).toBe(false);
  });

  it('maps a forbidden error and keeps it for display', async () => {
    const fetch = vi.fn(async () =>
      jsonResponse(
        {
          error: {
            code: 'FORBIDDEN',
            message: 'role cannot do this',
            requestId: 'srv_req_2',
            retryable: false,
          },
        },
        { status: 403 },
      ),
    ) as unknown as typeof globalThis.fetch;
    const result = await client(fetch).listMembers('ws_1');
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('FORBIDDEN');
    expect(result.error.status).toBe(403);
    expect(result.error.requiresSignIn).toBe(false);
  });

  it('signals session expiry so the app can route to sign-in', async () => {
    const expired = vi.fn();
    const fetch = vi.fn(async () =>
      jsonResponse(
        {
          error: { code: 'SESSION_EXPIRED', message: 'expired', requestId: 'r', retryable: false },
        },
        { status: 401 },
      ),
    ) as unknown as typeof globalThis.fetch;
    const result = await client(fetch, expired).getSession();
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.requiresSignIn).toBe(true);
    expect(expired).toHaveBeenCalledTimes(1);
  });

  it('never fabricates success from an unparseable error body', async () => {
    const fetch = vi.fn(
      async () => new Response('<html>gateway error</html>', { status: 502 }),
    ) as unknown as typeof globalThis.fetch;
    const result = await client(fetch).listWorkspaces();
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.status).toBe(502);
    expect(result.error.retryable).toBe(true);
  });

  it('sends an idempotency key on retry-safe creations', async () => {
    const calls: RequestInit[] = [];
    const fetch = vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) => {
      calls.push(init ?? {});
      return jsonResponse({ key: {}, secret: 'hk_dev_abcdefgh' });
    }) as unknown as typeof globalThis.fetch;
    await client(fetch).createKey('ws_1', 'app_1', { name: 'ci' });
    const headers = new Headers(calls[0]?.headers);
    expect(headers.get('idempotency-key')).toBe('key:ws_1:app_1:ci');
  });

  it('accepts a caller abort without retrying', async () => {
    const controller = new AbortController();
    const fetch = vi.fn(
      (_u: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          );
        }),
    ) as unknown as typeof globalThis.fetch;
    const promise = client(fetch).getProfile(controller.signal);
    controller.abort();
    const result = await promise;
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.retryable).toBe(false);
  });
});
