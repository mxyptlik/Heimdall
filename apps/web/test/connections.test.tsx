import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  AUTO_SWITCH_TEXT,
  Connections,
  planUsageText,
  renewalOf,
} from '../src/components/workspace/connections';
import { Shell } from '../src/components/workspace/shell';
import type {
  ConnectionProvider,
  ConnectionWithUsage,
  PlanUsageSnapshot,
  Workspace,
} from '../src/lib/workspace-api';

const push = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const actions = vi.hoisted(() => ({
  addConnection: vi.fn(),
  changeConnection: vi.fn(),
  removeConnection: vi.fn(),
  signOut: vi.fn(),
}));
vi.mock('../src/lib/workspace-actions', () => actions);

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    })),
  });
});

beforeEach(() => {
  actions.addConnection
    .mockReset()
    .mockResolvedValue({ ok: true, message: 'OpenRouter connected.' });
  actions.changeConnection.mockReset().mockResolvedValue({ ok: true, message: 'Saved.' });
  actions.removeConnection
    .mockReset()
    .mockResolvedValue({ ok: true, message: 'Connection deleted.' });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const providers: ConnectionProvider[] = [
  {
    id: 'openrouter',
    name: 'OpenRouter',
    description: 'One key for many model makers. You pay for what you use.',
    paid_by: 'use',
    formats: ['chat_completions', 'messages', 'responses'],
  },
  {
    id: 'opencode-go',
    name: 'OpenCode Go',
    description: 'The models included in your OpenCode Go plan.',
    paid_by: 'plan',
    formats: ['chat_completions'],
  },
];

function snapshot(overrides: Partial<PlanUsageSnapshot> = {}): PlanUsageSnapshot {
  return {
    connection_id: 'c1',
    provider: 'openrouter',
    state: 'ok',
    limit_reached: false,
    observed_at: '2026-12-25T00:00:00+00:00',
    renews_at: null,
    resets_at: null,
    next_check_at: null,
    attempts: 0,
    plan: 'credits',
    source: 'openrouter-credits',
    windows: [],
    error: null,
    detail: null,
    code: null,
    kind: null,
    used: null,
    remaining: null,
    limit: null,
    ...overrides,
  };
}

const paid: ConnectionWithUsage = {
  id: 'c1',
  provider: 'openrouter',
  provider_name: 'OpenRouter',
  description: providers[0]!.description,
  paid_by: 'use',
  label: 'Work key',
  ending: '1234',
  auto_switch: true,
  enabled: true,
  created_at: '2026-12-01T00:00:00+00:00',
  supported: true,
  usage: snapshot(),
};

const plan: ConnectionWithUsage = {
  id: 'c2',
  provider: 'opencode-go',
  provider_name: 'OpenCode Go',
  description: providers[1]!.description,
  paid_by: 'plan',
  label: 'Go plan',
  ending: '9876',
  auto_switch: false,
  enabled: false,
  created_at: '2026-12-02T00:00:00+00:00',
  supported: true,
  usage: snapshot({
    connection_id: 'c2',
    provider: 'opencode-go',
    state: 'exhausted',
    limit_reached: true,
    renews_at: '2026-12-31T12:00:00+00:00',
    windows: [
      {
        name: '5_hours',
        key: 'rolling',
        used: '100',
        remaining: '0',
        limit: '100',
        unit: 'percent',
        renews_at: '2026-12-31T12:00:00+00:00',
        resets_at: '2026-12-31T12:00:00+00:00',
        status: 'rate-limited',
        percent: '100',
      },
    ],
  }),
};

function renderConnections(overrides: Partial<Parameters<typeof Connections>[0]> = {}) {
  return render(
    <Connections
      workspace="ws/1"
      connections={[paid, plan]}
      providers={providers}
      available
      canManage
      {...overrides}
    />,
  );
}

describe('the connections list', () => {
  it('lists each connection with its provider, label, ending, badges and state', () => {
    renderConnections();
    expect(screen.getByText('OpenRouter')).toBeTruthy();
    expect(screen.getByText('Work key')).toBeTruthy();
    expect(screen.getByText('••••1234')).toBeTruthy();
    expect(screen.getByText('Pay-as-you-go')).toBeTruthy();
    expect(screen.getByText('Enabled')).toBeTruthy();
    expect(screen.getByText('OpenCode Go')).toBeTruthy();
    expect(screen.getByText('Go plan')).toBeTruthy();
    expect(screen.getByText('••••9876')).toBeTruthy();
    expect(screen.getByText('Plan')).toBeTruthy();
    expect(screen.getByText('Disabled')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Connect an account' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Rename' })).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: 'Delete' })).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Turn off' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Turn on' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Auto-switch' })).toHaveLength(1);
  });
  it('shows plan usage and known or unknown renewal times', () => {
    renderConnections();
    const paidRow = screen.getByText('Work key').closest('li')!;
    expect(within(paidRow).getByText('Plan usage: Available')).toBeTruthy();
    expect(within(paidRow).getByText('Renews: unknown')).toBeTruthy();
    const planRow = screen.getByText('Go plan').closest('li')!;
    expect(within(planRow).getByText(/Plan usage: Used up/)).toBeTruthy();
    expect(within(planRow).getByText(/5 hours 100% used/)).toBeTruthy();
    expect(
      within(planRow)
        .getByText(/^Renews:/)
        .querySelector('time')
        ?.getAttribute('datetime'),
    ).toBe('2026-12-31T12:00:00+00:00');
    expect(within(planRow).queryByRole('button', { name: 'Auto-switch' })).toBeNull();
  });
  it('says which models are not offered and when each is tried again', () => {
    const retry_at = '2026-12-26T18:00:00+00:00';
    renderConnections({
      connections: [{ ...paid, not_offered: [{ model: 'maker/gone', retry_at }] }, plan],
    });
    const row = screen.getByText('Work key').closest('li')!;
    const line = within(row).getByText(/Not offered: maker\/gone/);
    expect(line.textContent).toContain('The provider refused it for this key.');
    expect(line.querySelector('time')?.getAttribute('datetime')).toBe(retry_at);
    const other = screen.getByText('Go plan').closest('li')!;
    expect(within(other).queryByText(/Not offered/)).toBeNull();
  });

  it('says unknown when plan usage is unsupported or missing', () => {
    const unsupported: ConnectionWithUsage = {
      ...paid,
      id: 'c3',
      provider: 'openai',
      provider_name: 'OpenAI',
      label: 'Plain key',
      paid_by: 'use',
      supported: false,
      usage: null,
    };
    expect(planUsageText(unsupported)).toBe('unknown');
    expect(renewalOf(unsupported)).toBeNull();
    renderConnections({ connections: [unsupported] });
    const row = screen.getByText('Plain key').closest('li')!;
    expect(within(row).getByText('Plan usage: unknown')).toBeTruthy();
    expect(within(row).getByText('Renews: unknown')).toBeTruthy();
  });
  it('shows the unavailable notice and hides add controls', () => {
    renderConnections({ available: false, connections: [] });
    expect(
      screen.getByText('Connecting provider accounts is not set up on this server.'),
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Connect an account' })).toBeNull();
  });
  it('shows an empty state', () => {
    renderConnections({ connections: [] });
    expect(screen.getByRole('heading', { name: 'No connections yet' })).toBeTruthy();
    expect(screen.getByText(/Use Connect an account/)).toBeTruthy();
  });
  it('is read-only for developers and viewers', () => {
    renderConnections({ canManage: false });
    expect(screen.getByText(/Only an owner or admin/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Connect an account' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Rename' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Turn off' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Auto-switch' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
  });
});

describe('connecting an account', () => {
  it('offers a password key field and the required auto-switch wording, checked by default', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByLabelText<HTMLSelectElement>('Provider').value).toBe('openrouter');
    const key = within(dialog).getByLabelText<HTMLInputElement>('API key');
    expect([key.type, key.required, key.minLength, key.maxLength]).toEqual([
      'password',
      true,
      8,
      1000,
    ]);
    expect([key.getAttribute('autocomplete'), key.getAttribute('spellcheck')]).toEqual([
      'off',
      'false',
    ]);
    const name = within(dialog).getByLabelText<HTMLInputElement>('Name (optional)');
    expect(name.maxLength).toBe(100);
    const switchBox = within(dialog).getByRole<HTMLInputElement>('checkbox', {
      name: /Carry on with this account/,
    });
    expect(switchBox.checked).toBe(true);
    expect(within(dialog).getByText(AUTO_SWITCH_TEXT)).toBeTruthy();
    expect(
      dialog.querySelector<HTMLInputElement>('input[type="hidden"][name="auto_switch"]')?.value,
    ).toBe('true');
  });
  it('does not show the auto-switch option for a plan provider', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    await user.selectOptions(within(dialog).getByLabelText('Provider'), 'opencode-go');
    expect(within(dialog).queryByRole('checkbox')).toBeNull();
    expect(within(dialog).queryByText(AUTO_SWITCH_TEXT)).toBeNull();
    expect(
      dialog.querySelector<HTMLInputElement>('input[type="hidden"][name="auto_switch"]')?.value,
    ).toBe('true');
  });
  it('disables providers that are already connected', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [paid] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    const select = within(dialog).getByLabelText<HTMLSelectElement>('Provider');
    expect(select.value).toBe('opencode-go');
    expect(
      within(select).getByRole<HTMLOptionElement>('option', { name: 'OpenRouter' }).disabled,
    ).toBe(true);
    expect(
      within(select).getByRole<HTMLOptionElement>('option', { name: 'OpenCode Go' }).disabled,
    ).toBe(false);
  });
  it('submits the provider, name, key and switch and never shows the key again', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    await user.type(within(dialog).getByLabelText('Name (optional)'), ' Work ');
    await user.type(within(dialog).getByLabelText('API key'), 'secret-key-1234');
    await user.click(within(dialog).getByRole('button', { name: 'Connect' }));
    await waitFor(() => expect(actions.addConnection).toHaveBeenCalledTimes(1));
    const [before, form] = actions.addConnection.mock.calls[0]!;
    expect(before).toBeNull();
    expect(form).toBeInstanceOf(FormData);
    expect(Object.fromEntries((form as FormData).entries())).toEqual({
      workspace: 'ws/1',
      provider: 'openrouter',
      label: ' Work ',
      api_key: 'secret-key-1234',
      auto_switch: 'true',
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.body.innerHTML).not.toContain('secret-key-1234');
  });
  it('sends auto_switch false when it is turned off', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('checkbox', { name: /Carry on with this account/ }));
    await user.type(within(dialog).getByLabelText('API key'), 'secret-key-1234');
    await user.click(within(dialog).getByRole('button', { name: 'Connect' }));
    await waitFor(() => expect(actions.addConnection).toHaveBeenCalledTimes(1));
    const form = actions.addConnection.mock.calls[0]![1] as FormData;
    expect(form.get('auto_switch')).toBe('false');
  });
});

describe('managing a connection', () => {
  it('renames a connection and shows an API error while keeping the text', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({
      ok: false,
      message: 'A connection name must be 1 to 100 characters.',
    });
    renderConnections({ connections: [paid] });
    await user.click(screen.getByRole('button', { name: 'Rename' }));
    const dialog = screen.getByRole('dialog');
    const input = within(dialog).getByLabelText<HTMLInputElement>('Name');
    expect(input.value).toBe('Work key');
    await user.clear(input);
    await user.type(input, 'Personal key');
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect((await within(dialog).findByRole('alert')).textContent).toBe(
      'A connection name must be 1 to 100 characters.',
    );
    expect(input.value).toBe('Personal key');
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeTruthy();
    const [before, form] = actions.changeConnection.mock.calls[0]!;
    expect(before).toBeNull();
    const sent = form as FormData;
    expect(sent.get('workspace')).toBe('ws/1');
    expect(sent.get('connection')).toBe('c1');
    expect(sent.get('label')).toBe('Personal key');
    expect(sent.has('api_key')).toBe(false);
  });
  it('turns a connection off and shows a refusal from the server', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({
      ok: false,
      message: 'Only an owner or admin can change connections.',
    });
    renderConnections({ connections: [paid] });
    await user.click(screen.getByRole('button', { name: 'Turn off' }));
    expect((await screen.findByRole('alert')).textContent).toBe(
      'Only an owner or admin can change connections.',
    );
    const form = actions.changeConnection.mock.calls[0]![1] as FormData;
    expect(Object.fromEntries(form.entries())).toEqual({
      workspace: 'ws/1',
      connection: 'c1',
      enabled: 'false',
    });
  });
  it('turns a disabled connection back on', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [plan] });
    await user.click(screen.getByRole('button', { name: 'Turn on' }));
    await waitFor(() => expect(actions.changeConnection).toHaveBeenCalledTimes(1));
    const form = actions.changeConnection.mock.calls[0]![1] as FormData;
    expect(form.get('enabled')).toBe('true');
  });
  it('changes auto-switch for a paid connection with the required wording', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [paid] });
    expect(screen.getByText('Auto-switch: On')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Auto-switch' }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(AUTO_SWITCH_TEXT)).toBeTruthy();
    const box = within(dialog).getByRole<HTMLInputElement>('checkbox', {
      name: /Carry on with this account/,
    });
    expect(box.checked).toBe(true);
    await user.click(box);
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(actions.changeConnection).toHaveBeenCalledTimes(1));
    const form = actions.changeConnection.mock.calls[0]![1] as FormData;
    expect(Object.fromEntries(form.entries())).toEqual({
      workspace: 'ws/1',
      connection: 'c1',
      auto_switch: 'false',
    });
  });
  it('confirms deletion in a danger dialog and never sends the API key', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [paid] });
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog.textContent).toContain('Work key');
    expect(dialog.textContent).toContain('cannot be undone');
    await user.click(within(dialog).getByRole('button', { name: 'Delete connection' }));
    await waitFor(() => expect(actions.removeConnection).toHaveBeenCalledTimes(1));
    const [before, form] = actions.removeConnection.mock.calls[0]!;
    expect(before).toBeNull();
    expect(Object.fromEntries((form as FormData).entries())).toEqual({
      workspace: 'ws/1',
      connection: 'c1',
    });
  });
});

describe('the connections page navigation', () => {
  const workspace: Workspace = {
    id: 'ws/1',
    name: 'Acme',
    status: 'active',
    role: 'viewer',
    cap: '100.000000000',
    held: '0',
    spent: '0',
    requests_per_minute: 60,
    concurrent_requests: 2,
  };
  it('shows Connections to a viewer and keeps API keys hidden', () => {
    render(
      <Shell email="viewer@example.com" workspace={workspace} page="/connections">
        <p>content</p>
      </Shell>,
    );
    const nav = screen.getByRole('navigation', { name: 'Workspace' });
    expect(within(nav).getByRole('link', { name: 'Connections' }).getAttribute('href')).toBe(
      '/workspaces/ws%2F1/connections',
    );
    expect(
      within(nav).getByRole('link', { name: 'Connections' }).getAttribute('aria-current'),
    ).toBe('page');
    expect(within(nav).queryByRole('link', { name: 'API keys' })).toBeNull();
  });
  it('shows API keys to a developer alongside Connections', () => {
    render(
      <Shell
        email="dev@example.com"
        workspace={{ ...workspace, role: 'developer' }}
        page="/connections"
      >
        <p>content</p>
      </Shell>,
    );
    const nav = screen.getByRole('navigation', { name: 'Workspace' });
    expect(within(nav).getByRole('link', { name: 'API keys' })).toBeTruthy();
    expect(within(nav).getByRole('link', { name: 'Connections' })).toBeTruthy();
  });
});

describe('the time of the usage numbers', () => {
  const read: ConnectionWithUsage = { ...paid, supported: true, usage: snapshot() };

  it('is shown beside the numbers', () => {
    renderConnections({ connections: [read] });
    const time = screen.getByText(/^as of/).querySelector('time');
    expect(time?.getAttribute('dateTime')).toBe('2026-12-25T00:00:00+00:00');
  });

  it('is left out when the usage is unknown or has no time', () => {
    renderConnections({
      connections: [{ ...read, usage: snapshot({ state: 'unknown' }) }],
    });
    expect(screen.queryByText(/^as of/)).toBeNull();
    cleanup();
    renderConnections({ connections: [{ ...read, usage: snapshot({ observed_at: null }) }] });
    expect(screen.queryByText(/^as of/)).toBeNull();
  });
});
