import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('next/navigation', () => ({
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
const jar = [
  { name: 'heimdall', value: 'login-secret' },
  { name: 'heimdall_session', value: 'old-console' },
  { name: 'theme', value: 'dark' },
];
const set = vi.fn();
vi.mock('next/headers', () => ({
  cookies: async () => ({ getAll: () => jar, set }),
  headers: async () => new Headers({ origin: 'https://heimdall.example' }),
}));

import {
  createKey,
  invite,
  removePerson,
  setTraining,
  signOut,
} from '../src/lib/workspace-actions';
import { dollars } from '../src/lib/workspace-api';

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
afterEach(() => {
  vi.unstubAllGlobals();
  set.mockClear();
});

describe('workspace pages', () => {
  it('passes on only the sign-in cookie, with the browser origin', async () => {
    const fetcher = answer(201, { key: 'hd_once' });
    const result = await createKey(null, form({ name: 'app', days: '30' }));
    expect(result).toEqual({ ok: true, message: 'Key created.', secret: 'hd_once' });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toContain('/v1/workspaces/ws%2F1/keys');
    expect(init.headers).toMatchObject({
      cookie: 'heimdall=login-secret',
      origin: 'https://heimdall.example',
    });
    expect(JSON.parse(String(init.body))).toEqual({ name: 'app', expires_in_days: 30 });
  });

  it('says when an invitation was not emailed, and shows refusals', async () => {
    answer(201, { emailed: false });
    const unsent = await invite(null, form({ email: 'a@b.example', role: 'viewer' }));
    expect(unsent.message).toContain('no email was sent');
    answer(403, { error: { message: 'Only an owner can invite an owner.' } });
    const refused = await invite(null, form({ email: 'a@b.example', role: 'owner' }));
    expect(refused).toEqual({ ok: false, message: 'Only an owner can invite an owner.' });
  });

  it('names the keys that stopped working when someone is removed', async () => {
    answer(200, { keys_revoked: ['app', 'nightly'] });
    const removed = await removePerson(null, form({ member: 'm' }));
    expect(removed.message).toBe('Removed. These keys no longer work: app, nightly.');
  });

  it('changes only the choice about training', async () => {
    const saved = { setting: 'save', models: ['a/b'], blocked: ['c/d'], version: 'v1' };
    const fetcher = answer(200, { ...saved, no_training: false, models_left: 4 });
    const result = await setTraining(null, form({ no_training: 'on' }));
    expect(result.ok).toBe(true);
    const [, init] = fetcher.mock.calls[1]!;
    expect(init.method).toBe('PUT');
    expect(JSON.parse(String(init.body))).toEqual({ ...saved, no_training: true });
    await setTraining(null, form({}));
    expect(JSON.parse(String(fetcher.mock.calls[3]![1].body)).no_training).toBe(false);
  });

  it('does not claim a sign-out the server did not confirm', async () => {
    answer(503, { error: { message: 'down' } });
    await expect(signOut()).rejects.toThrow('problem=SIGN_OUT_FAILED');
    expect(set).not.toHaveBeenCalled();
    answer(204, null);
    await expect(signOut()).rejects.toThrow('redirect /workspaces');
    expect(set).toHaveBeenCalledTimes(2);
  });

  it('shows money without losing small amounts', () => {
    expect(['1.000000000', '0.000100000', '25.5'].map(dollars)).toEqual([
      '$1.00',
      '$0.0001',
      '$25.50',
    ]);
  });
});
