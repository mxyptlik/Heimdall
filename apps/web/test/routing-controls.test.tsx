import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import KeyPage from '../src/app/workspaces/[workspaceId]/keys/[keyId]/page';
import ModelsPage from '../src/app/workspaces/[workspaceId]/models/page';
import { CreateKey, KeyActions } from '../src/components/workspace/key-dialogs';
import { RoutingForm } from '../src/components/workspace/routing-form';
import { Toaster } from '../src/components/workspace/toast';
import type { ConnectionTargetChoice, Key, Routing } from '../src/lib/workspace-api';
import { changeKey, createKey, setRouting } from '../src/lib/workspace-actions';

const server = vi.hoisted(() => ({
  api: vi.fn(),
  role: 'owner',
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('../src/lib/workspace-api', async (original) => ({
  ...(await original<object>()),
  api: server.api,
}));
vi.mock('../src/lib/workspace-page', () => ({
  load: async () => ({ me: { email: 'a@b.c' }, workspace: { id: 'w', role: server.role } }),
  Problem: () => null,
}));
vi.mock('../src/components/workspace/shell', () => ({
  Shell: ({ children }: { children: React.ReactNode }) => <main>{children}</main>,
  PageHead: () => null,
}));

const TARGETS: ConnectionTargetChoice[] = [
  { kind: 'provider', id: 'openai', name: 'OpenAI' },
  { kind: 'provider', id: 'openrouter', name: 'OpenRouter' },
  { kind: 'provider_group', id: 'opencode', name: 'OpenCode' },
];
const ROUTING: Routing = {
  setting: 'balanced',
  models: [],
  blocked: [],
  no_training: false,
  version: 'v1',
  models_left: 5,
  warnings: [],
  pinned_model: null,
  connection_mode: 'any',
  connection_targets: [],
};
const KEY = {
  id: 'k',
  name: 'app',
  ending: 'abcd',
  status: 'active',
  environment: false,
  access: 'call',
  models: [],
  connection_targets: [{ kind: 'provider', id: 'openai' }],
  connection_mode: 'only',
  limit: null,
  limit_period: null,
  spent: '0',
  held: '0',
  requests_per_minute: null,
  expires_at: null,
  created_at: '2026-12-01T00:00:00Z',
} as unknown as Key;

const model = { id: 'maker/one', name: 'Model One', can: [], input_usd_per_million: null };

beforeEach(() => {
  server.role = 'owner';
  server.api.mockReset();
  server.api.mockResolvedValue({ ok: true, value: { models_left: 1, key: 'hd' } });
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify({ models: [model], total: 1, next: null }))),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const form = (values: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ workspace: 'w', key: 'k', ...values }))
    data.set(name, value);
  return data;
};
const sent = () => server.api.mock.lastCall![2] as Record<string, unknown>;
const base = { setting: 'balanced', scope: 'any', blocked: '' };
const keyBase = { name: 'app', scope: 'any', days: 'keep' };

describe('saving the routing choices', () => {
  it('sends a pinned model, and no list of models with it', async () => {
    await setRouting(null, form({ ...base, scope: 'one', pinned: 'maker/one', models: 'a/b' }));
    expect(sent()).toMatchObject({ pinned_model: 'maker/one', models: [] });
  });
  it('asks for a model before pinning none', async () => {
    const result = await setRouting(null, form({ ...base, scope: 'one', pinned: '' }));
    expect(result.ok).toBe(false);
    expect(server.api).not.toHaveBeenCalled();
  });
  it('clears an earlier pin only when there was one', async () => {
    await setRouting(null, form({ ...base, had_pin: 'true' }));
    expect(sent()['pinned_model']).toBeNull();
    await setRouting(null, form(base));
    expect(sent()).not.toHaveProperty('pinned_model');
  });
  it('sends the connection order, and leaves it alone when the form has none', async () => {
    const targets = 'provider_group:opencode\nprovider:openai';
    await setRouting(null, form({ ...base, connection_mode: 'prefer', targets }));
    expect(sent()).toMatchObject({
      connection_mode: 'prefer',
      connection_targets: [
        { kind: 'provider_group', id: 'opencode' },
        { kind: 'provider', id: 'openai' },
      ],
    });
    await setRouting(null, form({ ...base, connection_mode: 'any', targets }));
    expect(sent()).toMatchObject({ connection_mode: 'any', connection_targets: [] });
    await setRouting(null, form(base));
    expect(sent()).not.toHaveProperty('connection_mode');
    expect(sent()).not.toHaveProperty('connection_targets');
  });
  it('does not send connections that did not change', async () => {
    const same = { connection_mode: 'prefer', mode_before: 'prefer' };
    const targets = 'provider:retired\nprovider:openai';
    await setRouting(null, form({ ...base, ...same, targets, targets_before: targets }));
    expect(sent()).not.toHaveProperty('connection_mode');
    expect(sent()).not.toHaveProperty('connection_targets');
    // The order matters for a preference, but not for a plain allowlist.
    const turned = 'provider:openai\nprovider:retired';
    await setRouting(null, form({ ...base, ...same, targets: turned, targets_before: targets }));
    expect(sent()).toHaveProperty('connection_targets');
    const only = { connection_mode: 'only', mode_before: 'only' };
    await setRouting(null, form({ ...base, ...only, targets: turned, targets_before: targets }));
    expect(sent()).not.toHaveProperty('connection_targets');
  });
  it('asks for a connection before preferring none', async () => {
    const result = await setRouting(null, form({ ...base, connection_mode: 'only', targets: '' }));
    expect(result.ok).toBe(false);
    expect(server.api).not.toHaveBeenCalled();
  });
});

describe('saving a key', () => {
  const some = { connection_scope: 'some', targets: 'provider:openai' };
  it('sends changed connections, and nothing when they did not change', async () => {
    await changeKey(null, form({ ...keyBase, ...some, targets_before: '' }));
    expect(sent()['connection_targets']).toEqual([{ kind: 'provider', id: 'openai' }]);
    await changeKey(null, form({ ...keyBase, ...some, targets_before: 'provider:openai' }));
    expect(sent()).not.toHaveProperty('connection_targets');
    await changeKey(
      null,
      form({
        ...keyBase,
        connection_scope: 'some',
        targets: 'provider:openrouter\nprovider:openai',
        targets_before: 'provider:openai\nprovider:openrouter',
      }),
    );
    expect(sent()).not.toHaveProperty('connection_targets');
    await changeKey(
      null,
      form({ ...keyBase, connection_scope: 'any', targets_before: 'provider:openai' }),
    );
    expect(sent()['connection_targets']).toEqual([]);
    await changeKey(null, form(keyBase));
    expect(sent()).not.toHaveProperty('connection_targets');
  });
  it('makes a new key kept to connections, and refuses an empty choice', async () => {
    await createKey(null, form({ ...keyBase, ...some }));
    expect(sent()['connection_targets']).toEqual([{ kind: 'provider', id: 'openai' }]);
    server.api.mockClear();
    const result = await createKey(null, form({ ...keyBase, ...some, targets: '' }));
    expect(result.ok).toBe(false);
    expect(server.api).not.toHaveBeenCalled();
  });
});

const hidden = (name: string) =>
  document.querySelector<HTMLInputElement>(`input[name="${name}"]`)?.value;
const routingForm = (saved: Routing, targets: ConnectionTargetChoice[] | undefined = TARGETS) =>
  render(
    <Toaster>
      <RoutingForm workspace="w" saved={saved} targets={targets} />
    </Toaster>,
  );

describe('the routing form', () => {
  it('orders the preferred connections with the keyboard', async () => {
    const user = userEvent.setup();
    routingForm(ROUTING);
    await user.click(screen.getByRole('radio', { name: 'Prefer these connections' }));
    screen.getByRole('checkbox', { name: 'OpenAI' }).focus();
    await user.keyboard(' ');
    await user.click(screen.getByRole('checkbox', { name: 'OpenCode' }));
    expect(hidden('targets')).toBe('provider:openai\nprovider_group:opencode');
    const up = screen.getByRole('button', { name: 'Move OpenCode up' });
    up.focus();
    await user.keyboard('{Enter}');
    expect(hidden('targets')).toBe('provider_group:opencode\nprovider:openai');
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Move OpenCode up');
  });
  it('keeps a saved connection it has no name for', () => {
    routingForm({
      ...ROUTING,
      connection_mode: 'only',
      connection_targets: [{ kind: 'provider', id: 'retired' }],
    });
    expect(hidden('targets')).toBe('provider:retired');
    expect(screen.getByRole('checkbox', { name: 'retired (Not available now)' })).toBeTruthy();
  });
  it('shows a pinned model and picks another in its place', async () => {
    const user = userEvent.setup();
    routingForm({ ...ROUTING, pinned_model: 'old/pin' });
    expect(screen.getByRole<HTMLInputElement>('radio', { name: 'One model only' }).checked).toBe(
      true,
    );
    expect(hidden('pinned')).toBe('old/pin');
    await user.click((await screen.findAllByRole('checkbox', { name: 'Model One' }))[0]!);
    expect(hidden('pinned')).toBe('maker/one');
    expect(screen.queryByRole('button', { name: /^Select all shown: Pinned/ })).toBeNull();
  });
  it('says so when the connection choices could not be loaded', () => {
    render(
      <Toaster>
        <RoutingForm workspace="w" saved={ROUTING} />
      </Toaster>,
    );
    expect(document.querySelector('input[name="connection_mode"]')).toBeNull();
    expect(screen.getByRole('alert').textContent).toMatch(/connection choices could not be loaded/);
  });
  it('marks what the connections were, to tell whether they changed', () => {
    routingForm({
      ...ROUTING,
      connection_mode: 'only',
      connection_targets: [{ kind: 'provider', id: 'retired' }],
    });
    expect(hidden('mode_before')).toBe('only');
    expect(hidden('targets_before')).toBe('provider:retired');
    expect(screen.getByText(/no longer knows retired/i).textContent).toMatch(
      /stays saved and serves nothing until you untick it.*no request can be served/,
    );
  });
  it('does not say nothing can be served while another connection still can', () => {
    for (const [mode, ids] of [
      ['only', ['retired', 'openai']],
      ['prefer', ['retired']],
    ] as const) {
      routingForm({
        ...ROUTING,
        connection_mode: mode,
        connection_targets: ids.map((id) => ({ kind: 'provider' as const, id })),
      });
      const notice = screen.getByText(/no longer knows retired/i).textContent;
      expect(notice).toMatch(/stays saved/);
      expect(notice).not.toMatch(/no request can be served/);
      cleanup();
    }
  });
});

describe('a key form', () => {
  it('offers the connections when creating, and shows the saved ones when editing', async () => {
    const user = userEvent.setup();
    render(
      <Toaster>
        <CreateKey workspace="w" address={null} targets={TARGETS} />
        <KeyActions workspace="w" current={KEY} targets={TARGETS} />
      </Toaster>,
    );
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    expect(screen.getByRole<HTMLInputElement>('checkbox', { name: 'OpenAI' }).checked).toBe(true);
    expect(hidden('targets_before')).toBe('provider:openai');
  });
});

const page = async (role: string, routing: Routing) => {
  server.role = role;
  server.api.mockImplementation(async (path: string) => ({
    ok: true,
    value: path.endsWith('/options') ? { available_connection_targets: TARGETS } : routing,
  }));
  render(<Toaster>{await ModelsPage({ params: Promise.resolve({ workspaceId: 'w' }) })}</Toaster>);
};

describe('who sees what', () => {
  const saved: Routing = {
    ...ROUTING,
    pinned_model: 'maker/one',
    connection_mode: 'only',
    connection_targets: [{ kind: 'provider_group', id: 'opencode' }],
  };
  it.each(['owner', 'admin'])('lets an %s change them', async (role) => {
    await page(role, saved);
    expect(screen.getByRole('checkbox', { name: 'OpenCode' })).toBeTruthy();
  });
  it.each(['developer', 'viewer'])('only shows them to a %s', async (role) => {
    await page(role, saved);
    expect(document.querySelector('input')).toBeNull();
    expect(screen.getByText('maker/one')).toBeTruthy();
    expect(screen.getByText('Only OpenCode')).toBeTruthy();
  });
  it('says on the key pages when the connection choices could not be loaded', async () => {
    server.api.mockImplementation(async (path: string) =>
      path.endsWith('/keys/options')
        ? { ok: false, status: 0, message: 'no' }
        : {
            ok: true,
            value: path.endsWith('/keys') ? { keys: [KEY] } : { total: { requests: 0 } },
          },
    );
    render(await KeyPage({ params: Promise.resolve({ workspaceId: 'w', keyId: 'k' }) }));
    expect(screen.getByText(/connection choices could not be loaded/)).toBeTruthy();
  });
  async function keptTo(models: string[], own: unknown) {
    server.api.mockImplementation(async (path: string) => {
      if (path === '/v1/workspaces/w/models') return own;
      return {
        ok: true,
        value:
          path === '/v1/catalog/tree'
            ? { leaf_ids: ['maker/one'] }
            : path.endsWith('/keys/options')
              ? { available_connection_targets: TARGETS }
              : path.endsWith('/keys')
                ? { keys: [{ ...KEY, status: 'revoked', models }] }
                : { total: { requests: 0 } },
      };
    });
    render(await KeyPage({ params: Promise.resolve({ workspaceId: 'w', keyId: 'k' }) }));
  }
  const OWN = { ok: true, value: { models: [{ id: 'mine/own' }], total: 1 } };
  it('does not call a model only on your connections unavailable', async () => {
    await keptTo(['maker/one', 'mine/own', 'maker/retired'], OWN);
    expect(screen.getByText('maker/one, mine/own, maker/retired (Not available now)')).toBeTruthy();
  });
  it('asks for your own models only when the public list lacks one', async () => {
    await keptTo(['maker/one'], OWN);
    expect(server.api).not.toHaveBeenCalledWith('/v1/workspaces/w/models');
  });
  it('compares with the public list alone on a server without your own models', async () => {
    await keptTo(['mine/own'], { ok: false, status: 404, message: 'Not Found' });
    expect(screen.getByText('mine/own (Not available now)')).toBeTruthy();
  });
  it('shows what a key is kept to', async () => {
    server.api.mockImplementation(async (path: string) => ({
      ok: true,
      value: path.endsWith('/keys/options')
        ? { available_connection_targets: TARGETS }
        : path.endsWith('/keys')
          ? { keys: [{ ...KEY, status: 'revoked' }] }
          : { total: { requests: 0 } },
    }));
    render(await KeyPage({ params: Promise.resolve({ workspaceId: 'w', keyId: 'k' }) }));
    expect(screen.getByText('Only OpenAI')).toBeTruthy();
  });
});
