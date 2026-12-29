import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('next/navigation', () => ({
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
const jar = [
  { name: 'heimdall', value: 'login-secret' },
  { name: '__Host-heimdall', value: 'host-secret' },
  { name: 'theme', value: 'dark' },
];
const set = vi.fn();
const browser = { origin: 'https://heimdall.example' };
vi.mock('next/headers', () => ({
  cookies: async () => ({ getAll: () => jar, set }),
  headers: async () => new Headers(browser.origin ? { origin: browser.origin } : {}),
}));

import { revalidatePath } from 'next/cache';
import { addConnection, changeConnection, removeConnection } from '../src/lib/workspace-actions';
import { getConnections, getConnectionsUsage } from '../src/lib/workspace-api';

const SECRET = 'sk-very-secret-key-1234567890';
const shown = {
  id: 'c1',
  provider: 'openrouter',
  provider_name: 'OpenRouter',
  description: 'One key for many model makers. You pay for what you use.',
  paid_by: 'use',
  label: 'Work',
  ending: '7890',
  auto_switch: true,
  enabled: true,
  created_at: '2026-12-25T00:00:00+00:00',
};

function form(values: Record<string, string>, base: Record<string, string> = {}): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries({ workspace: 'ws/1', ...base, ...values })) {
    data.set(name, value);
  }
  return data;
}

function answer(status: number, body: unknown) {
  const fetcher = vi.fn(async (_url: string, _init: RequestInit) => {
    if (status === 204 && body === null) return new Response(null, { status });
    return new Response(body === null ? null : JSON.stringify(body), { status });
  });
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}

function apiError(status: number, code: string, message: string) {
  return { error: { message, type: 'invalid_request_error', param: null, code, billed: 'no' } };
}

function spyOnConsole() {
  return (['log', 'info', 'warn', 'error', 'debug'] as const).map((name) =>
    vi.spyOn(console, name).mockImplementation(() => undefined),
  );
}

const revalidated = vi.mocked(revalidatePath);

beforeEach(() => {
  revalidated.mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  set.mockClear();
});

describe('connection server actions: independent verification', () => {
  describe('addConnection', () => {
    it('POSTs the encoded workspace path with the exact body, cookie, origin and boolean auto_switch', async () => {
      const fetcher = answer(201, shown);
      const logs = spyOnConsole();
      const result = await addConnection(
        null,
        form({
          provider: ' openrouter ',
          label: ' Work ',
          api_key: ` ${SECRET} `,
          auto_switch: 'true',
        }),
      );

      expect(result).toEqual({ ok: true, message: 'OpenRouter connected.' });
      expect(JSON.stringify(result)).not.toContain(SECRET);
      expect(result).not.toHaveProperty('secret');

      const [url, init] = fetcher.mock.calls[0]!;
      expect(url).toBe('http://127.0.0.1:8080/v1/workspaces/ws%2F1/connections');
      expect(init.method).toBe('POST');
      expect(init.headers).toEqual({
        cookie: 'heimdall=login-secret; __Host-heimdall=host-secret',
        accept: 'application/json',
        origin: 'https://heimdall.example',
        'content-type': 'application/json',
      });
      expect(url).not.toContain(SECRET);
      expect(JSON.stringify(init.headers)).not.toContain(SECRET);

      const sent = JSON.parse(String(init.body)) as Record<string, unknown>;
      expect(Object.keys(sent)).toEqual(['provider', 'label', 'api_key', 'auto_switch']);
      expect(sent).toEqual({
        provider: 'openrouter',
        label: 'Work',
        api_key: SECRET,
        auto_switch: true,
      });
      expect(typeof sent['auto_switch']).toBe('boolean');

      expect(revalidated).toHaveBeenCalledTimes(1);
      expect(revalidated).toHaveBeenCalledWith('/workspaces', 'layout');
      for (const log of logs) {
        expect(JSON.stringify(log.mock.calls)).not.toContain(SECRET);
      }
    });

    it('defaults auto_switch to true when absent and sends an explicit boolean false', async () => {
      const fetcher = answer(201, shown);
      const missing = await addConnection(
        null,
        form({ provider: 'openrouter', label: '', api_key: SECRET }),
      );
      expect(missing).toEqual({ ok: true, message: 'OpenRouter connected.' });
      expect(JSON.parse(String(fetcher.mock.calls[0]![1].body)).auto_switch).toBe(true);

      await addConnection(
        null,
        form({ provider: 'openrouter', label: '', api_key: SECRET, auto_switch: 'false' }),
      );
      const second = JSON.parse(String(fetcher.mock.calls[1]![1].body));
      expect(second.auto_switch).toBe(false);
      expect(typeof second.auto_switch).toBe('boolean');
    });

    it('falls back to the provider id when provider_name is empty', async () => {
      answer(201, { ...shown, provider: 'openrouter', provider_name: '' });
      const result = await addConnection(
        null,
        form({ provider: 'openrouter', label: '', api_key: SECRET }),
      );
      expect(result).toEqual({ ok: true, message: 'openrouter connected.' });
    });

    it.each([
      [400, 'INVALID_REQUEST', "Enter the provider's API key."],
      [
        409,
        'CONNECTION_EXISTS',
        'That provider is already connected. Remove it before adding another key.',
      ],
      [
        503,
        'CONNECTIONS_UNAVAILABLE',
        'Connecting provider accounts is not set up on this server.',
      ],
    ])(
      'surfaces the %i API error message safely without echoing the key',
      async (status, code, message) => {
        answer(status, apiError(status, code, message));
        const logs = spyOnConsole();
        const result = await addConnection(
          null,
          form({ provider: 'openrouter', label: '', api_key: SECRET, auto_switch: 'true' }),
        );
        expect(result).toEqual({ ok: false, message });
        expect(JSON.stringify(result)).not.toContain(SECRET);
        expect(revalidated).not.toHaveBeenCalled();
        for (const log of logs) {
          expect(JSON.stringify(log.mock.calls)).not.toContain(SECRET);
        }
      },
    );

    it('surfaces a signed-out reply and a network failure without the key', async () => {
      answer(401, apiError(401, 'UNAUTHENTICATED', 'Please sign in.'));
      const signedOut = await addConnection(
        null,
        form({ provider: 'openrouter', label: '', api_key: SECRET }),
      );
      expect(signedOut).toEqual({
        ok: false,
        message:
          'You are signed out. Sign in again in another tab, then try again here. What you typed is kept.',
      });

      vi.stubGlobal(
        'fetch',
        vi.fn(async () => {
          throw new Error('connection refused');
        }),
      );
      const offline = await addConnection(
        null,
        form({ provider: 'openrouter', label: '', api_key: SECRET }),
      );
      expect(offline).toEqual({
        ok: false,
        message: 'Heimdall is not answering. Try again soon.',
      });
      expect(JSON.stringify(offline)).not.toContain(SECRET);
    });
  });

  describe('changeConnection', () => {
    it('PATCHes the encoded connection id with only a label change', async () => {
      const fetcher = answer(200, { ...shown, label: 'Personal' });
      const result = await changeConnection(
        null,
        form({
          connection: 'c/1',
          label: ' Personal ',
          api_key: SECRET,
          unknown_field: 'ignored',
        }),
      );
      expect(result).toEqual({ ok: true, message: 'Renamed.' });
      const [url, init] = fetcher.mock.calls[0]!;
      expect(url).toBe('http://127.0.0.1:8080/v1/workspaces/ws%2F1/connections/c%2F1');
      expect(init.method).toBe('PATCH');
      expect(init.headers).toMatchObject({
        cookie: 'heimdall=login-secret; __Host-heimdall=host-secret',
        origin: 'https://heimdall.example',
        'content-type': 'application/json',
      });
      expect(JSON.parse(String(init.body))).toEqual({ label: 'Personal' });
      expect(String(init.body)).not.toContain(SECRET);
      expect(revalidated).toHaveBeenCalledWith('/workspaces', 'layout');
    });

    it('sends only enabled as a boolean when turning a connection on or off', async () => {
      const fetcher = answer(200, { ...shown, enabled: false });
      const off = await changeConnection(
        null,
        form({ connection: 'c1', enabled: 'false', api_key: SECRET }),
      );
      expect(off).toEqual({ ok: true, message: 'Connection turned off.' });
      const sent = JSON.parse(String(fetcher.mock.calls[0]![1].body));
      expect(sent).toEqual({ enabled: false });
      expect(typeof sent.enabled).toBe('boolean');

      answer(200, { ...shown, enabled: true });
      const on = await changeConnection(null, form({ connection: 'c1', enabled: 'true' }));
      expect(on).toEqual({ ok: true, message: 'Connection turned on.' });
    });

    it('sends only auto_switch as a boolean', async () => {
      const fetcher = answer(200, { ...shown, auto_switch: false });
      const off = await changeConnection(null, form({ connection: 'c1', auto_switch: 'false' }));
      expect(off).toEqual({ ok: true, message: 'Auto-switch turned off.' });
      expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ auto_switch: false });

      answer(200, { ...shown, auto_switch: true });
      const on = await changeConnection(null, form({ connection: 'c1', auto_switch: 'true' }));
      expect(on).toEqual({ ok: true, message: 'Auto-switch turned on.' });
    });

    it('refuses an empty change before calling the API', async () => {
      const fetcher = answer(200, shown);
      const result = await changeConnection(null, form({ connection: 'c1' }));
      expect(result).toEqual({ ok: false, message: 'Nothing to change.' });
      expect(fetcher).not.toHaveBeenCalled();
      expect(revalidated).not.toHaveBeenCalled();
    });

    it.each([
      [400, 'INVALID_REQUEST', 'A connection name must be 1 to 100 characters.'],
      [409, 'CONFLICT', 'That connection cannot be changed right now.'],
      [
        503,
        'CONNECTIONS_UNAVAILABLE',
        'Connecting provider accounts is not set up on this server.',
      ],
    ])('surfaces the %i error without revalidating', async (status, code, message) => {
      answer(status, apiError(status, code, message));
      const result = await changeConnection(null, form({ connection: 'c1', label: 'New name' }));
      expect(result).toEqual({ ok: false, message });
      expect(revalidated).not.toHaveBeenCalled();
    });
  });

  describe('removeConnection', () => {
    it('DELETEs the encoded connection id and accepts an empty 204 reply', async () => {
      const fetcher = answer(204, null);
      const result = await removeConnection(null, form({ connection: 'c/1' }));
      expect(result).toEqual({ ok: true, message: 'Connection deleted.' });
      const [url, init] = fetcher.mock.calls[0]!;
      expect(url).toBe('http://127.0.0.1:8080/v1/workspaces/ws%2F1/connections/c%2F1');
      expect(init.method).toBe('DELETE');
      expect(init.body).toBeUndefined();
      expect(init.headers).toEqual({
        cookie: 'heimdall=login-secret; __Host-heimdall=host-secret',
        accept: 'application/json',
        origin: 'https://heimdall.example',
      });
      expect(revalidated).toHaveBeenCalledTimes(1);
      expect(revalidated).toHaveBeenCalledWith('/workspaces', 'layout');
    });

    it('surfaces a delete error and does not revalidate', async () => {
      answer(404, apiError(404, 'NOT_FOUND', 'There is no such connection.'));
      const result = await removeConnection(null, form({ connection: 'c1' }));
      expect(result).toEqual({ ok: false, message: 'There is no such connection.' });
      expect(revalidated).not.toHaveBeenCalled();
    });
  });

  describe('connections API helpers', () => {
    it('GETs connections and usage with encoded workspace ids, cookie and origin', async () => {
      const listed = answer(200, { connections: [shown], providers: [], available: true });
      expect(await getConnections('ws/1')).toEqual({
        ok: true,
        value: { connections: [shown], providers: [], available: true },
      });
      expect(listed.mock.calls[0]![0]).toBe(
        'http://127.0.0.1:8080/v1/workspaces/ws%2F1/connections',
      );
      expect(listed.mock.calls[0]![1].method).toBe('GET');
      expect(listed.mock.calls[0]![1].headers).toMatchObject({
        cookie: 'heimdall=login-secret; __Host-heimdall=host-secret',
        origin: 'https://heimdall.example',
      });
      expect(listed.mock.calls[0]![1].body).toBeUndefined();

      const plans = answer(200, { connections: [] });
      expect(await getConnectionsUsage('ws/1')).toEqual({
        ok: true,
        value: { connections: [] },
      });
      expect(plans.mock.calls[0]![0]).toBe(
        'http://127.0.0.1:8080/v1/workspaces/ws%2F1/connections/usage',
      );
      expect(plans.mock.calls[0]![1].method).toBe('GET');
    });

    it('returns API error messages from list and usage calls', async () => {
      answer(503, apiError(503, 'CONNECTIONS_UNAVAILABLE', 'Please try again soon.'));
      expect(await getConnections('ws/1')).toEqual({
        ok: false,
        status: 503,
        message: 'Please try again soon.',
      });
      answer(403, apiError(403, 'FORBIDDEN', 'Not allowed.'));
      expect(await getConnectionsUsage('ws/1')).toEqual({
        ok: false,
        status: 403,
        message: 'Not allowed.',
      });
    });
  });
});
