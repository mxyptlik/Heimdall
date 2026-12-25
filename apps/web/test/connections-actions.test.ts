import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('next/navigation', () => ({
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
const jar = [
  { name: 'heimdall', value: 'login-secret' },
  { name: 'other', value: 'not-ours' },
];
const set = vi.fn();
vi.mock('next/headers', () => ({
  cookies: async () => ({ getAll: () => jar, set }),
  headers: async () => new Headers({ origin: 'https://heimdall.example' }),
}));

import { revalidatePath } from 'next/cache';
import { addConnection, changeConnection, removeConnection } from '../src/lib/workspace-actions';
import { getConnections, getConnectionsUsage } from '../src/lib/workspace-api';

function form(values: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries({ workspace: 'ws/1', ...values }))
    data.set(name, value);
  return data;
}
function answer(status: number, body: unknown) {
  const fetcher = vi.fn(
    async (_url: string, _init: RequestInit) =>
      new Response(body === null ? null : JSON.stringify(body), { status }),
  );
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}
const revalidated = vi.mocked(revalidatePath);

beforeEach(() => {
  revalidated.mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  set.mockClear();
});

const shown = {
  id: 'c1',
  provider: 'openrouter',
  provider_name: 'OpenRouter',
  description: 'One key for many model makers. You pay for what you use.',
  paid_by: 'use',
  label: 'Work',
  ending: '1234',
  auto_switch: true,
  enabled: true,
  created_at: '2026-12-25T00:00:00+00:00',
};

describe('connection pages', () => {
  it('reads connections and plan usage for a workspace', async () => {
    const listed = answer(200, { connections: [shown], providers: [], available: true });
    const found = await getConnections('ws/1');
    expect(found.ok).toBe(true);
    expect(listed.mock.calls[0]![0]).toContain('/v1/workspaces/ws%2F1/connections');
    expect(listed.mock.calls[0]![1].method).toBe('GET');
    const usage = answer(200, { connections: [] });
    const plans = await getConnectionsUsage('ws/1');
    expect(plans.ok).toBe(true);
    expect(usage.mock.calls[0]![0]).toContain('/v1/workspaces/ws%2F1/connections/usage');
  });

  it('adds a connection with the key only in the POST body and never returns it', async () => {
    const fetcher = answer(201, shown);
    const result = await addConnection(
      null,
      form({
        provider: ' openrouter ',
        label: ' Work ',
        api_key: ' secret-key-1234 ',
        auto_switch: 'on',
      }),
    );
    expect(result).toEqual({ ok: true, message: 'OpenRouter connected.' });
    expect(JSON.stringify(result)).not.toContain('secret-key-1234');
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toContain('/v1/workspaces/ws%2F1/connections');
    expect(init.method).toBe('POST');
    expect(init.headers).toMatchObject({
      cookie: 'heimdall=login-secret',
      origin: 'https://heimdall.example',
      'content-type': 'application/json',
    });
    expect(JSON.parse(String(init.body))).toEqual({
      provider: 'openrouter',
      label: 'Work',
      api_key: 'secret-key-1234',
      auto_switch: true,
    });
    expect(revalidated).toHaveBeenCalledWith('/workspaces', 'layout');
  });

  it('defaults auto_switch to true and sends an explicit false', async () => {
    const fetcher = answer(201, shown);
    await addConnection(
      null,
      form({ provider: 'openrouter', label: '', api_key: 'secret-key-1234' }),
    );
    expect(JSON.parse(String(fetcher.mock.calls[0]![1].body)).auto_switch).toBe(true);
    await addConnection(
      null,
      form({
        provider: 'openrouter',
        label: '',
        api_key: 'secret-key-1234',
        auto_switch: 'false',
      }),
    );
    expect(JSON.parse(String(fetcher.mock.calls[1]![1].body)).auto_switch).toBe(false);
  });

  it('renames a connection without sending a key', async () => {
    const fetcher = answer(200, { ...shown, label: 'Personal' });
    const result = await changeConnection(
      null,
      form({ connection: 'c/1', label: ' Personal ', api_key: 'should-not-be-sent' }),
    );
    expect(result).toEqual({ ok: true, message: 'Renamed.' });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toContain('/v1/workspaces/ws%2F1/connections/c%2F1');
    expect(init.method).toBe('PATCH');
    expect(JSON.parse(String(init.body))).toEqual({ label: 'Personal' });
    expect(String(init.body)).not.toContain('should-not-be-sent');
    expect(revalidated).toHaveBeenCalledWith('/workspaces', 'layout');
  });

  it('turns a connection on and off', async () => {
    const fetcher = answer(200, { ...shown, enabled: false });
    const result = await changeConnection(null, form({ connection: 'c1', enabled: 'false' }));
    expect(result).toEqual({ ok: true, message: 'Connection turned off.' });
    expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ enabled: false });
    answer(200, { ...shown, enabled: true });
    const on = await changeConnection(null, form({ connection: 'c1', enabled: 'true' }));
    expect(on).toEqual({ ok: true, message: 'Connection turned on.' });
  });

  it('changes auto_switch and refuses an empty change', async () => {
    const fetcher = answer(200, { ...shown, auto_switch: false });
    const result = await changeConnection(null, form({ connection: 'c1', auto_switch: 'false' }));
    expect(result).toEqual({ ok: true, message: 'Auto-switch turned off.' });
    expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ auto_switch: false });
    const none = await changeConnection(null, form({ connection: 'c1' }));
    expect(none).toEqual({ ok: false, message: 'Nothing to change.' });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('removes a connection', async () => {
    const fetcher = answer(204, null);
    const result = await removeConnection(null, form({ connection: 'c1' }));
    expect(result).toEqual({ ok: true, message: 'Connection deleted.' });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toContain('/v1/workspaces/ws%2F1/connections/c1');
    expect(init.method).toBe('DELETE');
    expect(init.body).toBeUndefined();
    expect(revalidated).toHaveBeenCalledWith('/workspaces', 'layout');
  });

  it('passes duplicate provider and validation messages back as they are', async () => {
    answer(409, {
      error: {
        code: 'CONNECTION_EXISTS',
        message: 'That provider is already connected. Remove it before adding another key.',
      },
    });
    const duplicate = await addConnection(
      null,
      form({ provider: 'openrouter', label: '', api_key: 'secret-key-1234' }),
    );
    expect(duplicate).toEqual({
      ok: false,
      message: 'That provider is already connected. Remove it before adding another key.',
    });
    expect(revalidated).not.toHaveBeenCalled();
    answer(400, {
      error: {
        code: 'INVALID_REQUEST',
        message: 'A connection name must be 1 to 100 characters.',
      },
    });
    const invalid = await changeConnection(null, form({ connection: 'c1', label: '' }));
    expect(invalid).toEqual({
      ok: false,
      message: 'A connection name must be 1 to 100 characters.',
    });
    expect(revalidated).not.toHaveBeenCalled();
  });
});
