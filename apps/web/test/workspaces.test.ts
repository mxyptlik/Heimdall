import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('next/navigation', () => ({
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
const jar = [
  { name: 'heimdall', value: 'login-secret' },
  { name: 'other', value: 'not-ours' },
  { name: 'theme', value: 'dark' },
];
const set = vi.fn();
vi.mock('next/headers', () => ({
  cookies: async () => ({ getAll: () => jar, set }),
  headers: async () => new Headers({ origin: 'https://heimdall.example' }),
}));

import {
  changeKey,
  createKey,
  deleteAccount,
  deleteWorkspace,
  invite,
  removePerson,
  replaceKey,
  setRouting,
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
    expect(result).toEqual({ ok: true, message: '', secret: 'hd_once' });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toContain('/v1/workspaces/ws%2F1/keys');
    expect(init.headers).toMatchObject({
      cookie: 'heimdall=login-secret',
      origin: 'https://heimdall.example',
    });
    expect(JSON.parse(String(init.body))).toEqual({
      name: 'app',
      models: [],
      limit_usd: null,
      limit_period: null,
      requests_per_minute: null,
      expires_in_days: 30,
    });
  });

  it('sends every limit of a key, and leaves its expiry alone when told to', async () => {
    const fetcher = answer(200, {});
    const values = { key: 'k', name: 'app', models: 'a/b,\n c/d', limit: '5' };
    await changeKey(null, form({ ...values, period: 'day', per_minute: '9', days: 'keep' }));
    const [url, init] = fetcher.mock.calls[0]!;
    expect([init.method, url.endsWith('/keys/k')]).toEqual(['PATCH', true]);
    expect(JSON.parse(String(init.body))).toEqual({
      name: 'app',
      models: ['a/b', 'c/d'],
      limit_usd: '5',
      limit_period: 'day',
      requests_per_minute: 9,
    });
  });

  it('shows a replaced key once and says how long the old one works', async () => {
    answer(200, { key: 'hdk_new', old_key_works_until: '2026-12-25T10:30:00+00:00' });
    const replaced = await replaceKey(null, form({ key: 'k', grace: '24' }));
    expect(replaced.secret).toBe('hdk_new');
    expect(replaced.message).toContain('2026-12-25 10:30 UTC');
  });

  it('says when an invitation was not emailed, and shows refusals', async () => {
    answer(201, { emailed: false });
    const unsent = await invite(null, form({ email: 'a@b.example', role: 'viewer' }));
    expect(unsent.copy).toBe('https://heimdall.example/workspaces');
    answer(403, { error: { message: 'Only an owner can invite an owner.' } });
    const refused = await invite(null, form({ email: 'a@b.example', role: 'owner' }));
    expect(refused).toEqual({ ok: false, message: 'Only an owner can invite an owner.' });
  });

  it('names the keys that stopped working when someone is removed', async () => {
    answer(200, { keys_revoked: ['app', 'nightly'] });
    const removed = await removePerson(null, form({ member: 'm' }));
    expect(removed.message).toBe('Removed. These keys no longer work: app, nightly.');
  });

  it('saves every choice about models at once, guarded by the version', async () => {
    const fetcher = answer(200, { models_left: 2, warnings: [] });
    const picked = { setting: 'save', scope: 'some', models: 'a/b\nc/d', blocked: 'e/f' };
    const result = await setRouting(null, form({ ...picked, no_training: 'on', version: 'v1' }));
    expect(result.message).toBe('Saved. Heimdall can choose from 2 models.');
    const sent = () => JSON.parse(String(fetcher.mock.lastCall![1].body));
    expect(sent()).toEqual({
      setting: 'save',
      models: ['a/b', 'c/d'],
      blocked: ['e/f'],
      no_training: true,
      version: 'v1',
    });
    await setRouting(null, form({ ...picked, scope: 'any' }));
    expect(sent()).toMatchObject({ models: [], no_training: false, version: null });
  });

  it('never reads "only models I choose" with none chosen as "any model"', async () => {
    const fetcher = answer(200, {});
    const none = form({ name: 'app', key: 'k', scope: 'some', models: '' });
    for (const save of [setRouting, createKey, changeKey])
      expect((await save(null, none)).ok).toBe(false);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('does not claim a sign-out the server did not confirm', async () => {
    answer(503, { error: { message: 'down' } });
    await expect(signOut(new FormData())).rejects.toThrow('problem=SIGN_OUT_FAILED');
    expect(set).not.toHaveBeenCalled();
    answer(204, null);
    await expect(signOut(new FormData())).rejects.toThrow('redirect /workspaces');
    expect(set).toHaveBeenCalledTimes(2);
  });

  it('signs out only when the account was really deleted', async () => {
    answer(409, { error: { message: 'You are the only owner of Acme.' } });
    const refused = await deleteAccount(null, form({ typed: 'me@example.com' }));
    expect(refused).toEqual({ ok: false, message: 'You are the only owner of Acme.' });
    expect(set).not.toHaveBeenCalled();
    const fetcher = answer(204, null);
    expect((await deleteAccount(null, form({ typed: 'me@example.com' }))).ok).toBe(true);
    expect(fetcher.mock.calls[0]![0]).toContain('/auth/delete-account');
    expect(set).toHaveBeenCalledTimes(2);
  });

  it('sends the name that was typed when deleting a workspace', async () => {
    const fetcher = answer(204, null);
    await deleteWorkspace(null, form({ typed: ' Acme ' }));
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toContain('/v1/workspaces/ws%2F1/delete');
    expect(JSON.parse(String(init.body))).toEqual({ typed: 'Acme' });
  });

  it('shows money without losing small amounts', () => {
    expect(['1.000000000', '0.000100000', '25.5'].map(dollars)).toEqual([
      '$1.00',
      '$0.0001',
      '$25.50',
    ]);
  });
});
