import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { Connections } from '../src/components/workspace/connections';
import { KeyActions } from '../src/components/workspace/key-dialogs';
import type { ConnectionWithUsage, Key } from '../src/lib/workspace-api';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));

const actions = vi.hoisted(() => ({
  addConnection: vi.fn(),
  changeConnection: vi.fn(),
  removeConnection: vi.fn(),
  reorderConnections: vi.fn(),
  setModelOff: vi.fn(),
  changeKey: vi.fn(),
  createKey: vi.fn(),
  replaceKey: vi.fn(),
  revokeKey: vi.fn(),
}));
vi.mock('../src/lib/workspace-actions', () => actions);

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: () => ({
      matches: false,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }),
  });
});

beforeEach(() => {
  actions.reorderConnections.mockReset().mockResolvedValue({ ok: true, message: 'Order saved.' });
  actions.setModelOff.mockReset().mockResolvedValue({ ok: true, message: 'Saved.' });
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) =>
      Response.json(
        url.startsWith('/v1/catalog')
          ? {
              models: [
                {
                  id: 'maker/one',
                  name: 'One',
                  maker: 'maker',
                  input_usd_per_million: null,
                  output_usd_per_million: null,
                },
              ],
              total: 1,
              next: null,
            }
          : { models: [], total: 0 },
      ),
    ),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function connection(id: string, extra: Partial<ConnectionWithUsage> = {}): ConnectionWithUsage {
  return {
    id,
    provider: id,
    provider_name: id,
    description: '',
    paid_by: 'use',
    label: `Account ${id}`,
    ending: 'abcd',
    auto_switch: true,
    enabled: true,
    created_at: '2026-12-25T00:00:00+00:00',
    supported: false,
    usage: null,
    ...extra,
  };
}

function show(connections: ConnectionWithUsage[], canManage = true) {
  return render(
    <Connections
      workspace="w1"
      connections={connections}
      providers={[]}
      available
      canManage={canManage}
    />,
  );
}

const sent = (mock: ReturnType<typeof vi.fn>, at = 0) =>
  Object.fromEntries((mock.mock.calls[at]?.[1] as FormData).entries());

describe('connection order', () => {
  it('sends the whole list in the new order, by keyboard', async () => {
    const user = userEvent.setup();
    show([connection('a'), connection('b'), connection('c')]);
    screen.getByRole('button', { name: 'Move Account b up' }).focus();
    await user.keyboard('{Enter}');
    await waitFor(() => expect(actions.reorderConnections).toHaveBeenCalledTimes(1));
    expect(sent(actions.reorderConnections)).toEqual({
      workspace: 'w1',
      order: 'b,a,c',
      seen: 'a,b,c',
    });
  });

  it('does nothing at the ends', async () => {
    const user = userEvent.setup();
    show([connection('a'), connection('b')]);
    const up = screen.getByRole('button', { name: 'Move Account a up' });
    expect(up.getAttribute('aria-disabled')).toBe('true');
    await user.click(up);
    await user.click(screen.getByRole('button', { name: 'Move Account b down' }));
    expect(actions.reorderConnections).not.toHaveBeenCalled();
  });

  it('sends one change while one is being saved', async () => {
    const user = userEvent.setup();
    let finish: (value: unknown) => void = () => undefined;
    actions.reorderConnections.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    show([connection('a'), connection('b'), connection('c')]);
    const down = screen.getByRole('button', { name: 'Move Account a down' });
    await user.dblClick(down);
    await user.click(screen.getByRole('button', { name: 'Move Account c up' }));
    expect(actions.reorderConnections).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Saving the order…')).toBeTruthy();
    finish({ ok: true, message: 'Order saved.' });
    await waitFor(() => expect(screen.queryByText('Saving the order…')).toBeNull());
  });

  it('says why an order was refused', async () => {
    const user = userEvent.setup();
    actions.reorderConnections.mockResolvedValue({ ok: false, message: 'No such connection.' });
    show([connection('a'), connection('b')]);
    await user.click(screen.getByRole('button', { name: 'Move Account a down' }));
    expect((await screen.findByRole('alert')).textContent).toBe('No such connection.');
  });

  it('is not offered to members, who still see what is off', () => {
    show([connection('a', { models_off: ['maker/one'] }), connection('b')], false);
    expect(screen.queryByRole('button', { name: /Move|Models/ })).toBeNull();
    expect(screen.getByText('Turned off: maker/one')).toBeTruthy();
  });
});

describe('models on a connection', () => {
  async function open(off: string[] = []) {
    const user = userEvent.setup();
    show([connection('a', { models_off: off })]);
    await user.click(screen.getByRole('button', { name: 'Models on Account a' }));
    return { user, dialog: within(screen.getByRole('dialog')) };
  }

  it('turns one model off', async () => {
    const { user, dialog } = await open();
    await user.click(await dialog.findByRole('checkbox', { name: 'One' }));
    expect(sent(actions.setModelOff)).toEqual({
      workspace: 'w1',
      connection: 'a',
      model: 'maker/one',
      off: 'true',
    });
  });

  const ownReply = (own: () => Response) =>
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url.startsWith('/v1/workspaces/w1/models')
          ? own()
          : Response.json({
              models: [
                {
                  id: 'maker/one',
                  name: 'One',
                  maker: 'maker',
                  input_usd_per_million: null,
                  output_usd_per_million: null,
                },
              ],
              total: 1,
              next: null,
            }),
      ),
    );

  it('turns off a model only your connections offer', async () => {
    ownReply(() =>
      Response.json({
        models: [
          {
            id: 'mine/own',
            name: 'Own',
            maker: 'mine',
            input_usd_per_million: null,
            output_usd_per_million: null,
          },
        ],
        total: 1,
      }),
    );
    const { user, dialog } = await open();
    await user.click(await dialog.findByRole('checkbox', { name: 'Own' }));
    expect(sent(actions.setModelOff)).toMatchObject({ model: 'mine/own', off: 'true' });
  });

  it('still lists the public models on a server without your own', async () => {
    ownReply(() => new Response('{}', { status: 404 }));
    const { dialog } = await open();
    expect(await dialog.findByRole('checkbox', { name: 'One' })).toBeTruthy();
  });

  it('turns a model back on, even one the list lacks', async () => {
    const { user, dialog } = await open(['maker/old']);
    await user.click(dialog.getByRole('button', { name: 'Turn on maker/old' }));
    expect(sent(actions.setModelOff)).toMatchObject({ model: 'maker/old', off: 'false' });
  });

  it('queues a second tick made while the first is saving', async () => {
    let finish: (value: unknown) => void = () => undefined;
    actions.setModelOff.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)));
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        Response.json(
          url.startsWith('/v1/catalog')
            ? {
                models: ['One', 'Two'].map((name) => ({
                  id: `maker/${name.toLowerCase()}`,
                  name,
                  maker: 'maker',
                  input_usd_per_million: null,
                  output_usd_per_million: null,
                })),
                total: 2,
                next: null,
              }
            : { models: [], total: 0 },
        ),
      ),
    );
    const { user, dialog } = await open();
    const one = await dialog.findByRole<HTMLInputElement>('checkbox', { name: 'One' });
    const two = dialog.getByRole<HTMLInputElement>('checkbox', { name: 'Two' });
    await user.click(one);
    await user.click(two);
    expect(one.checked).toBe(true);
    expect(two.checked).toBe(true);
    expect(actions.setModelOff).toHaveBeenCalledTimes(1);
    expect(dialog.getByText('Saving…')).toBeTruthy();
    finish({ ok: true, message: 'Saved.' });
    await waitFor(() => expect(actions.setModelOff).toHaveBeenCalledTimes(2));
    expect(sent(actions.setModelOff, 1)).toMatchObject({ model: 'maker/two', off: 'true' });
  });

  it('shows a refusal', async () => {
    actions.setModelOff.mockResolvedValue({ ok: false, message: 'There is no such model.' });
    const { user, dialog } = await open();
    const box = await dialog.findByRole<HTMLInputElement>('checkbox', { name: 'One' });
    await user.click(box);
    expect((await dialog.findByRole('alert')).textContent).toBe('There is no such model.');
    expect(box.checked).toBe(false);
  });

  it('keeps the keyboard in place after turning a model on', async () => {
    const user = userEvent.setup();
    const view = (off: string[]) => (
      <Connections
        workspace="w1"
        connections={[connection('a', { models_off: off })]}
        providers={[]}
        available
        canManage
      />
    );
    const shown = render(view(['m/a', 'm/b']));
    actions.setModelOff.mockImplementation(async () => {
      shown.rerender(view(['m/b']));
      return { ok: true, message: 'Saved.' };
    });
    await user.click(screen.getByRole('button', { name: 'Models on Account a' }));
    const dialog = within(screen.getByRole('dialog'));
    dialog.getByRole('button', { name: 'Turn on m/a' }).focus();
    await user.keyboard('{Enter}');
    await waitFor(() =>
      expect(document.activeElement).toBe(dialog.getByRole('button', { name: 'Turn on m/b' })),
    );
  });

  it('says why no more can be ticked at 200', async () => {
    const { dialog } = await open(Array.from({ length: 200 }, (_, at) => `m/${at}`));
    expect(dialog.getByText(/200 models are turned off/)).toBeTruthy();
  });
});

describe('key dialog', () => {
  it('labels a model that is gone', async () => {
    const user = userEvent.setup();
    const key = {
      id: 'k1',
      name: 'Agent',
      models: ['maker/one', 'maker/old'],
      expires_at: null,
      limit: null,
      limit_period: null,
      requests_per_minute: null,
    } as unknown as Key;
    render(<KeyActions workspace="w1" current={key} gone={['maker/old']} />);
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    const chosen = within(screen.getByRole('list', { name: 'Chosen models' }));
    const rows = chosen.getAllByRole('listitem').map((row) => row.textContent);
    expect(rows[0]).not.toContain('Not available now');
    expect(rows[1]).toContain('Not available now');
  });
});
