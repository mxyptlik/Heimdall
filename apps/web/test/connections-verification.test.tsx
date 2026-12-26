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
import { Toaster } from '../src/components/workspace/toast';
import type {
  Connection,
  ConnectionProvider,
  ConnectionWithUsage,
  PlanUsageSnapshot,
  PlanUsageWindow,
  Workspace,
} from '../src/lib/workspace-api';
import ConnectionsPage, {
  metadata as connectionsMetadata,
} from '../src/app/workspaces/[workspaceId]/connections/page';

const push = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const actions = vi.hoisted(() => ({
  addConnection: vi.fn(),
  changeConnection: vi.fn(),
  removeConnection: vi.fn(),
  signOut: vi.fn(),
}));
vi.mock('../src/lib/workspace-actions', () => actions);

const apiMocks = vi.hoisted(() => ({
  getConnections: vi.fn(),
  getConnectionsUsage: vi.fn(),
}));
vi.mock('../src/lib/workspace-api', () => ({
  api: vi.fn(),
  getConnections: apiMocks.getConnections,
  getConnectionsUsage: apiMocks.getConnectionsUsage,
}));

const loadMock = vi.hoisted(() => vi.fn());
vi.mock('../src/lib/workspace-page', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/lib/workspace-page')>();
  return { ...actual, load: loadMock };
});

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
  apiMocks.getConnections.mockReset();
  apiMocks.getConnectionsUsage.mockReset();
  loadMock.mockReset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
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

function windowOf(overrides: Partial<PlanUsageWindow> = {}): PlanUsageWindow {
  return {
    name: '5_hours',
    key: 'rolling',
    used: '50',
    remaining: '50',
    limit: '100',
    unit: 'percent',
    renews_at: null,
    resets_at: null,
    status: 'ok',
    percent: '50',
    ...overrides,
  };
}

const rawPaid: Connection = {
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
};

const rawPlan: Connection = {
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
};

const paid: ConnectionWithUsage = {
  ...rawPaid,
  supported: true,
  usage: snapshot(),
};

const plan: ConnectionWithUsage = {
  ...rawPlan,
  supported: true,
  usage: snapshot({
    connection_id: 'c2',
    provider: 'opencode-go',
    state: 'exhausted',
    limit_reached: true,
    renews_at: '2026-12-31T12:00:00+00:00',
    windows: [
      windowOf({
        used: '100',
        remaining: '0',
        percent: '100',
        renews_at: '2026-12-31T12:00:00+00:00',
        resets_at: '2026-12-31T12:00:00+00:00',
        status: 'rate-limited',
      }),
    ],
  }),
};

const REQUIRED_AUTO_SWITCH_WORDING =
  'When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings.';

function renderConnections(
  overrides: Partial<Parameters<typeof Connections>[0]> = {},
  { toaster = false }: { toaster?: boolean } = {},
) {
  const content = (
    <Connections
      workspace="ws/1"
      connections={[paid, plan]}
      providers={providers}
      available
      canManage
      {...overrides}
    />
  );
  return render(toaster ? <Toaster>{content}</Toaster> : content);
}

const baseWorkspace: Workspace = {
  id: 'ws/1',
  name: 'Acme',
  status: 'active',
  role: 'owner',
  cap: '100.000000000',
  held: '0',
  spent: '0',
  requests_per_minute: 60,
  concurrent_requests: 2,
};

describe('plan usage and renewal formatting: independent verification', () => {
  it('keeps the paid auto-switch sentence verbatim', () => {
    expect(AUTO_SWITCH_TEXT).toBe(REQUIRED_AUTO_SWITCH_WORDING);
  });

  it('formats percent, money, count, remaining and status windows', () => {
    expect(planUsageText(paid)).toBe('Available');
    expect(
      planUsageText({
        ...paid,
        usage: snapshot({ windows: [windowOf()] }),
      }),
    ).toBe('Available · 5 hours 50% used, 50% left');
    expect(
      planUsageText({
        ...paid,
        usage: snapshot({
          windows: [
            windowOf({
              name: 'credits',
              key: 'credits',
              unit: 'usd',
              used: '1.500000000',
              remaining: '8.500000000',
              limit: '10.000000000',
              percent: null,
            }),
          ],
        }),
      }),
    ).toBe('Available · credits $1.50 of $10.00 used');
    expect(
      planUsageText({
        ...paid,
        usage: snapshot({
          windows: [
            windowOf({
              name: 'requests',
              unit: 'count',
              used: '3',
              remaining: '7',
              limit: '10',
              percent: null,
            }),
          ],
        }),
      }),
    ).toBe('Available · requests 3 of 10 used');
    expect(
      planUsageText({
        ...paid,
        usage: snapshot({
          windows: [
            windowOf({
              name: 'requests',
              unit: 'count',
              used: null,
              remaining: '7',
              limit: null,
              percent: null,
            }),
          ],
        }),
      }),
    ).toBe('Available · requests 7 left');
    expect(
      planUsageText({
        ...paid,
        usage: snapshot({
          windows: [
            windowOf({
              name: 'requests',
              unit: 'count',
              used: null,
              remaining: null,
              limit: null,
              percent: null,
              status: 'rate-limited',
            }),
          ],
        }),
      }),
    ).toBe('Available · requests rate-limited');
  });

  it('maps every state word and returns unknown for missing, unsupported or unknown usage', () => {
    expect(planUsageText({ ...paid, usage: snapshot({ state: 'limited' }) })).toBe('Limited');
    expect(planUsageText({ ...paid, usage: snapshot({ state: 'exhausted' }) })).toBe('Used up');
    expect(planUsageText({ ...paid, usage: snapshot({ state: 'something-new' }) })).toBe(
      'something-new',
    );
    expect(
      planUsageText({
        ...paid,
        usage: snapshot({ state: 'unknown', windows: [windowOf()] }),
      }),
    ).toBe('unknown');
    expect(planUsageText({ ...paid, supported: false, usage: snapshot() })).toBe('unknown');
    expect(planUsageText({ ...paid, usage: null })).toBe('unknown');
  });

  it('uses only reported renewal times, in order, and never guesses', () => {
    const windowWithTime = windowOf({ renews_at: '2026-12-31T00:00:00+00:00' });
    expect(
      renewalOf({
        ...paid,
        usage: snapshot({
          renews_at: '2026-12-30T00:00:00+00:00',
          windows: [windowWithTime],
        }),
      }),
    ).toBe('2026-12-30T00:00:00+00:00');
    expect(
      renewalOf({
        ...paid,
        usage: snapshot({
          resets_at: '2026-12-29T00:00:00+00:00',
          windows: [windowWithTime],
        }),
      }),
    ).toBe('2026-12-29T00:00:00+00:00');
    expect(renewalOf({ ...paid, usage: snapshot({ windows: [windowWithTime] }) })).toBe(
      '2026-12-31T00:00:00+00:00',
    );
    expect(
      renewalOf({
        ...paid,
        usage: snapshot({
          windows: [
            windowOf({
              renews_at: null,
              resets_at: '2026-12-28T00:00:00+00:00',
            }),
          ],
        }),
      }),
    ).toBe('2026-12-28T00:00:00+00:00');
    expect(renewalOf({ ...paid, usage: snapshot() })).toBeNull();
    expect(
      renewalOf({
        ...paid,
        supported: false,
        usage: snapshot({ renews_at: '2026-12-30T00:00:00+00:00' }),
      }),
    ).toBeNull();
  });
});

describe('the connections list: independent verification', () => {
  it('renders provider, label, ending, badges, states and plan usage', () => {
    renderConnections();
    const paidRow = screen.getByText('Work key').closest('li')!;
    expect(within(paidRow).getByText('OpenRouter')).toBeTruthy();
    expect(within(paidRow).getByText('••••1234')).toBeTruthy();
    expect(within(paidRow).getByText('Pay-as-you-go')).toBeTruthy();
    expect(within(paidRow).getByText('Enabled')).toBeTruthy();
    expect(within(paidRow).getByText('Plan usage: Available')).toBeTruthy();
    expect(within(paidRow).getByText('Renews: unknown')).toBeTruthy();
    expect(within(paidRow).getByText('Auto-switch: On')).toBeTruthy();

    const planRow = screen.getByText('Go plan').closest('li')!;
    expect(within(planRow).getByText('OpenCode Go')).toBeTruthy();
    expect(within(planRow).getByText('••••9876')).toBeTruthy();
    expect(within(planRow).getByText('Plan')).toBeTruthy();
    expect(within(planRow).getByText('Disabled')).toBeTruthy();
    expect(within(planRow).getByText(/Plan usage: Used up · 5 hours 100% used/)).toBeTruthy();
    expect(
      within(planRow)
        .getByText(/^Renews:/)
        .querySelector('time')
        ?.getAttribute('datetime'),
    ).toBe('2026-12-31T12:00:00+00:00');
    expect(within(planRow).queryByText(/Auto-switch:/)).toBeNull();
  });

  it('shows known OpenRouter credits and auto-switch off for a paid connection', () => {
    const withCredits: ConnectionWithUsage = {
      ...paid,
      auto_switch: false,
      usage: snapshot({
        renews_at: '2026-12-30T08:15:00+00:00',
        windows: [
          windowOf({
            name: 'credits',
            key: 'credits',
            unit: 'usd',
            used: '1.500000000',
            remaining: '8.500000000',
            limit: '10.000000000',
            percent: null,
          }),
        ],
      }),
    };
    renderConnections({ connections: [withCredits] });
    const row = screen.getByText('Work key').closest('li')!;
    expect(
      within(row).getByText('Plan usage: Available · credits $1.50 of $10.00 used'),
    ).toBeTruthy();
    expect(within(row).getByText('Auto-switch: Off')).toBeTruthy();
    expect(
      within(row)
        .getByText(/^Renews:/)
        .querySelector('time')
        ?.getAttribute('datetime'),
    ).toBe('2026-12-30T08:15:00+00:00');
  });

  it('shows unknown usage and renewal for an unsupported connection', () => {
    const unsupported: ConnectionWithUsage = {
      ...paid,
      id: 'c3',
      provider: 'openai',
      provider_name: 'OpenAI',
      label: 'Plain key',
      supported: false,
      usage: null,
    };
    renderConnections({ connections: [unsupported] });
    const row = screen.getByText('Plain key').closest('li')!;
    expect(within(row).getByText('Plan usage: unknown')).toBeTruthy();
    expect(within(row).getByText('Renews: unknown')).toBeTruthy();
  });

  it('shows the empty state to a manager and to a non-manager', () => {
    const first = renderConnections({ connections: [] });
    expect(screen.getByRole('heading', { name: 'No connections yet' })).toBeTruthy();
    expect(
      screen.getByText('Use Connect an account to add a provider account this workspace can use.'),
    ).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Connect an account' })).toBeTruthy();
    first.unmount();

    renderConnections({ connections: [], canManage: false });
    expect(screen.getByRole('heading', { name: 'No connections yet' })).toBeTruthy();
    expect(
      screen.getByText('An owner or admin can connect a provider account this workspace can use.'),
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Connect an account' })).toBeNull();
  });

  it('shows the unavailable notice and hides add controls even for managers', () => {
    renderConnections({ available: false, connections: [] });
    const notice = screen.getByRole('status');
    expect(notice.textContent).toBe('Connecting provider accounts is not set up on this server.');
    expect(screen.queryByRole('button', { name: 'Connect an account' })).toBeNull();
    expect(screen.getByText('No provider accounts are connected.')).toBeTruthy();
  });

  it('hides every management control for developer and viewer roles', () => {
    renderConnections({ canManage: false });
    expect(
      screen.getByText(
        'Only an owner or admin of this workspace can connect, change, or remove provider accounts.',
      ),
    ).toBeTruthy();
    for (const name of [
      'Connect an account',
      'Rename',
      'Turn off',
      'Turn on',
      'Auto-switch',
      'Delete',
    ]) {
      expect(screen.queryByRole('button', { name })).toBeNull();
    }
  });

  it('shows all management controls to owners and admins', () => {
    renderConnections({ canManage: true });
    expect(screen.getByRole('button', { name: 'Connect an account' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Rename' })).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Turn off' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Turn on' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Auto-switch' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Delete' })).toHaveLength(2);
  });
});

describe('connecting an account: independent verification', () => {
  it('opens an accessible dialog with the required fields and checked auto-switch default', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    const heading = within(dialog).getByRole('heading', { name: 'Connect an account' });
    expect(dialog.getAttribute('aria-labelledby')).toBe(heading.id);

    const select = within(dialog).getByLabelText<HTMLSelectElement>('Provider');
    expect(select.required).toBe(true);
    expect(select.value).toBe('openrouter');
    expect(
      within(select).getByRole<HTMLOptionElement>('option', { name: 'OpenRouter' }).disabled,
    ).toBe(false);

    const label = within(dialog).getByLabelText<HTMLInputElement>('Name (optional)');
    expect(label.type).toBe('text');
    expect(label.maxLength).toBe(100);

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
    expect(key.getAttribute('aria-describedby')).toBeTruthy();

    const box = within(dialog).getByRole<HTMLInputElement>('checkbox', {
      name: /Carry on with this account/,
    });
    expect(box.checked).toBe(true);
    expect(within(dialog).getByText(REQUIRED_AUTO_SWITCH_WORDING)).toBeTruthy();
    expect(
      dialog.querySelector<HTMLInputElement>('input[type="hidden"][name="auto_switch"]')?.value,
    ).toBe('true');
  });

  it('hides the auto-switch option and wording for a plan provider, and restores them for a paid one', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    const select = within(dialog).getByLabelText('Provider');

    await user.selectOptions(select, 'opencode-go');
    expect(within(dialog).queryByRole('checkbox')).toBeNull();
    expect(within(dialog).queryByText(REQUIRED_AUTO_SWITCH_WORDING)).toBeNull();
    expect(
      dialog.querySelector<HTMLInputElement>('input[type="hidden"][name="auto_switch"]')?.value,
    ).toBe('true');

    await user.selectOptions(select, 'openrouter');
    const box = within(dialog).getByRole<HTMLInputElement>('checkbox', {
      name: /Carry on with this account/,
    });
    expect(box.checked).toBe(true);
    expect(within(dialog).getByText(REQUIRED_AUTO_SWITCH_WORDING)).toBeTruthy();
  });

  it('disables already-connected providers and picks the first unconnected one', async () => {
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

  it('says so when every provider is already connected', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [paid, plan] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    expect(
      within(dialog).getByText(
        'Every provider is already connected. Remove one to connect a different key.',
      ),
    ).toBeTruthy();
    for (const option of within(dialog).getAllByRole<HTMLOptionElement>('option')) {
      expect(option.disabled).toBe(true);
    }
  });

  it('announces when the server offers no providers', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [], providers: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('alert').textContent).toBe(
      'No provider accounts can be connected on this server.',
    );
    expect(within(dialog).queryAllByRole('option')).toHaveLength(0);
  });

  it('submits the exact form values and never renders the key again', async () => {
    const user = userEvent.setup();
    const logs = (['log', 'info', 'warn', 'error', 'debug'] as const).map((name) =>
      vi.spyOn(console, name).mockImplementation(() => undefined),
    );
    renderConnections({ connections: [] }, { toaster: true });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    await user.type(within(dialog).getByLabelText('Name (optional)'), ' Work ');
    await user.type(within(dialog).getByLabelText('API key'), 'sk-secret-key-1234');

    await user.click(within(dialog).getByRole('button', { name: 'Connect' }));
    await waitFor(() => expect(actions.addConnection).toHaveBeenCalledTimes(1));
    const [before, form] = actions.addConnection.mock.calls[0]!;
    expect(before).toBeNull();
    expect(form).toBeInstanceOf(FormData);
    expect(Object.fromEntries((form as FormData).entries())).toEqual({
      workspace: 'ws/1',
      provider: 'openrouter',
      label: ' Work ',
      api_key: 'sk-secret-key-1234',
      auto_switch: 'true',
    });

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('status').textContent).toContain('OpenRouter connected.');
    expect(document.body.innerHTML).not.toContain('sk-secret-key-1234');
    expect(screen.getByRole('status').textContent).not.toContain('sk-secret-key-1234');
    for (const log of logs) {
      expect(JSON.stringify(log.mock.calls)).not.toContain('sk-secret-key-1234');
    }
  });

  it('shows an API refusal in the dialog without echoing the key', async () => {
    const user = userEvent.setup();
    actions.addConnection.mockResolvedValueOnce({
      ok: false,
      message: 'That provider is already connected. Remove it before adding another key.',
    });
    renderConnections({ connections: [] }, { toaster: true });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    await user.type(within(dialog).getByLabelText('API key'), 'sk-secret-key-1234');
    await user.click(within(dialog).getByRole('button', { name: 'Connect' }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert.textContent).toBe(
      'That provider is already connected. Remove it before adding another key.',
    );
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('');
    expect(document.body.innerHTML).not.toContain('sk-secret-key-1234');
  });

  it('shows an unavailable-server refusal in the dialog', async () => {
    const user = userEvent.setup();
    actions.addConnection.mockResolvedValueOnce({
      ok: false,
      message: 'Connecting provider accounts is not set up on this server.',
    });
    renderConnections({ connections: [] });
    await user.click(screen.getByRole('button', { name: 'Connect an account' }));
    const dialog = screen.getByRole('dialog');
    await user.type(within(dialog).getByLabelText('API key'), 'sk-secret-key-1234');
    await user.click(within(dialog).getByRole('button', { name: 'Connect' }));
    expect((await within(dialog).findByRole('alert')).textContent).toBe(
      'Connecting provider accounts is not set up on this server.',
    );
  });

  it('traps focus, closes on Escape, asks before discarding typed text and restores focus', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [] });
    const trigger = screen.getByRole('button', { name: 'Connect an account' });
    await user.click(trigger);
    const dialog = screen.getByRole('dialog');
    expect(dialog.contains(document.activeElement)).toBe(true);

    const submit = within(dialog).getByRole('button', { name: 'Connect' });
    submit.focus();
    await user.tab();
    expect((document.activeElement as HTMLElement).getAttribute('aria-label')).toBe(
      'Close this window',
    );
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(submit);

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(trigger);

    await user.click(trigger);
    const reopened = screen.getByRole('dialog');
    const name = within(reopened).getByLabelText<HTMLInputElement>('Name (optional)');
    await user.type(name, 'Keep me');
    await user.keyboard('{Escape}');
    expect(reopened.contains(within(reopened).getByText('Close without saving?'))).toBe(true);
    await user.click(within(reopened).getByRole('button', { name: 'Keep editing' }));
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(name.value).toBe('Keep me');
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', { name: 'Close it' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('managing a connection: independent verification', () => {
  it('renames a connection, closes the dialog and shows the success toast', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({ ok: true, message: 'Renamed.' });
    renderConnections({ connections: [paid] }, { toaster: true });
    await user.click(screen.getByRole('button', { name: 'Rename' }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('heading', { name: 'Rename “Work key”' })).toBeTruthy();
    const input = within(dialog).getByLabelText<HTMLInputElement>('Name');
    expect(input.value).toBe('Work key');
    await user.clear(input);
    await user.type(input, 'Personal key');
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(actions.changeConnection).toHaveBeenCalledTimes(1));
    const form = actions.changeConnection.mock.calls[0]![1] as FormData;
    expect(Object.fromEntries(form.entries())).toEqual({
      workspace: 'ws/1',
      connection: 'c1',
      label: 'Personal key',
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('status').textContent).toContain('Renamed.');
  });

  it('keeps the rename dialog and typed name when the API refuses', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({
      ok: false,
      message: 'A connection name must be 1 to 100 characters.',
    });
    renderConnections({ connections: [paid] });
    await user.click(screen.getByRole('button', { name: 'Rename' }));
    const dialog = screen.getByRole('dialog');
    const input = within(dialog).getByLabelText<HTMLInputElement>('Name');
    await user.clear(input);
    await user.type(input, 'Personal key');
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect((await within(dialog).findByRole('alert')).textContent).toBe(
      'A connection name must be 1 to 100 characters.',
    );
    expect(input.value).toBe('Personal key');
    expect(screen.getByRole('dialog')).toBeTruthy();
  });

  it('turns a connection off and shows the success toast', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({
      ok: true,
      message: 'Connection turned off.',
    });
    renderConnections({ connections: [paid] }, { toaster: true });
    await user.click(screen.getByRole('button', { name: 'Turn off' }));
    await waitFor(() => expect(actions.changeConnection).toHaveBeenCalledTimes(1));
    const form = actions.changeConnection.mock.calls[0]![1] as FormData;
    expect(Object.fromEntries(form.entries())).toEqual({
      workspace: 'ws/1',
      connection: 'c1',
      enabled: 'false',
    });
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toContain('Connection turned off.'),
    );
  });

  it('turns a disabled connection back on', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({
      ok: true,
      message: 'Connection turned on.',
    });
    renderConnections({ connections: [plan] }, { toaster: true });
    await user.click(screen.getByRole('button', { name: 'Turn on' }));
    await waitFor(() => expect(actions.changeConnection).toHaveBeenCalledTimes(1));
    const form = actions.changeConnection.mock.calls[0]![1] as FormData;
    expect(Object.fromEntries(form.entries())).toEqual({
      workspace: 'ws/1',
      connection: 'c2',
      enabled: 'true',
    });
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toContain('Connection turned on.'),
    );
  });

  it('shows an enable/disable refusal inline and keeps the control usable', async () => {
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
    expect(screen.getByRole('button', { name: 'Turn off' })).toBeTruthy();
  });

  it('turns auto-switch off for a paid connection with the required wording', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({
      ok: true,
      message: 'Auto-switch turned off.',
    });
    renderConnections({ connections: [paid] }, { toaster: true });
    await user.click(screen.getByRole('button', { name: 'Auto-switch' }));
    const dialog = screen.getByRole('dialog');
    expect(
      within(dialog).getByRole('heading', { name: 'Auto-switch for “Work key”' }),
    ).toBeTruthy();
    expect(within(dialog).getByText(REQUIRED_AUTO_SWITCH_WORDING)).toBeTruthy();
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
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('status').textContent).toContain('Auto-switch turned off.');
  });

  it('shows an auto-switch refusal in the dialog', async () => {
    const user = userEvent.setup();
    actions.changeConnection.mockResolvedValueOnce({
      ok: false,
      message: 'That connection cannot be changed right now.',
    });
    renderConnections({ connections: [paid] });
    await user.click(screen.getByRole('button', { name: 'Auto-switch' }));
    const dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect((await within(dialog).findByRole('alert')).textContent).toBe(
      'That connection cannot be changed right now.',
    );
    expect(screen.getByRole('dialog')).toBeTruthy();
  });

  it('confirms deletion, starts on Cancel, closes on Escape without acting, then deletes', async () => {
    const user = userEvent.setup();
    renderConnections({ connections: [paid] }, { toaster: true });
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    let dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('heading', { name: 'Delete “Work key”?' })).toBeTruthy();
    expect(dialog.textContent).toContain(
      'Heimdall stops using this account at once. You can connect the provider again later. This cannot be undone.',
    );
    expect(document.activeElement?.textContent).toBe('Cancel');
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(actions.removeConnection).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Delete' }));
    dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete connection' }));
    await waitFor(() => expect(actions.removeConnection).toHaveBeenCalledTimes(1));
    const [before, form] = actions.removeConnection.mock.calls[0]!;
    expect(before).toBeNull();
    expect(Object.fromEntries((form as FormData).entries())).toEqual({
      workspace: 'ws/1',
      connection: 'c1',
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('status').textContent).toContain('Connection deleted.');
  });

  it('shows a delete refusal in the confirmation dialog', async () => {
    const user = userEvent.setup();
    actions.removeConnection.mockResolvedValueOnce({
      ok: false,
      message: 'Only an owner or admin can remove connections.',
    });
    renderConnections({ connections: [paid] });
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete connection' }));
    expect((await within(dialog).findByRole('alert')).textContent).toBe(
      'Only an owner or admin can remove connections.',
    );
    expect(screen.getByRole('dialog')).toBeTruthy();
  });

  it('never renders any API key value in the component markup', () => {
    renderConnections();
    expect(document.body.innerHTML).not.toMatch(/api[_-]?key/i);
    expect(document.body.innerHTML).not.toContain('sk-secret');
  });
});

describe('the Connections shell link: independent verification', () => {
  it.each(['viewer', 'developer', 'admin', 'owner'] as const)(
    'shows Connections with aria-current for a %s',
    (role) => {
      render(
        <Shell
          email="person@example.com"
          workspace={{ ...baseWorkspace, role }}
          page="/connections"
        >
          <p>content</p>
        </Shell>,
      );
      const nav = screen.getByRole('navigation', { name: 'Workspace' });
      const link = within(nav).getByRole('link', { name: 'Connections' });
      expect(link.getAttribute('href')).toBe('/workspaces/ws%2F1/connections');
      expect(link.getAttribute('aria-current')).toBe('page');
      expect(
        within(nav).getByRole('link', { name: 'Overview' }).getAttribute('aria-current'),
      ).toBeNull();
      const apiKeys = within(nav).queryByRole('link', { name: 'API keys' });
      if (role === 'viewer') expect(apiKeys).toBeNull();
      else expect(apiKeys).toBeTruthy();
    },
  );
});

describe('the Connections page: independent verification', () => {
  const me = { id: 'u1', email: 'person@example.com', workspaces: [] };

  function stubPage(role: Workspace['role']) {
    loadMock.mockResolvedValue({
      me,
      workspace: { ...baseWorkspace, role },
    });
    apiMocks.getConnections.mockResolvedValue({
      ok: true,
      value: { connections: [rawPaid, rawPlan], providers, available: true },
    });
    apiMocks.getConnectionsUsage.mockResolvedValue({
      ok: true,
      value: {
        connections: [
          {
            ...rawPaid,
            supported: true,
            usage: snapshot({
              windows: [
                windowOf({
                  name: 'credits',
                  key: 'credits',
                  unit: 'usd',
                  used: '1.500000000',
                  remaining: '8.500000000',
                  limit: '10.000000000',
                  percent: null,
                }),
              ],
            }),
          },
          { ...rawPlan, supported: true, usage: plan.usage! },
        ],
      },
    });
  }

  async function renderPage() {
    const element = await ConnectionsPage({ params: Promise.resolve({ workspaceId: 'ws/1' }) });
    return render(element);
  }

  it('exports the Connections title and keeps the console out of search', () => {
    expect(connectionsMetadata).toEqual({
      title: 'Connections',
      robots: { index: false },
    });
  });

  it('uses Shell page="connections", merges plan usage and shows manager controls for an owner', async () => {
    stubPage('owner');
    await renderPage();
    expect(screen.getByRole('heading', { level: 1, name: 'Connections' })).toBeTruthy();
    expect(screen.getByText('The provider accounts this workspace can use.')).toBeTruthy();
    expect(screen.getByText('How this page works')).toBeTruthy();
    const nav = screen.getByRole('navigation', { name: 'Workspace' });
    expect(
      within(nav).getByRole('link', { name: 'Connections' }).getAttribute('aria-current'),
    ).toBe('page');
    expect(screen.getByRole('button', { name: 'Connect an account' })).toBeTruthy();
    expect(screen.getByText('Plan usage: Available · credits $1.50 of $10.00 used')).toBeTruthy();
    expect(apiMocks.getConnections).toHaveBeenCalledWith('ws/1');
    expect(apiMocks.getConnectionsUsage).toHaveBeenCalledWith('ws/1');
  });

  it('gives an admin the manager controls too', async () => {
    stubPage('admin');
    await renderPage();
    expect(screen.getByRole('button', { name: 'Connect an account' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Delete' })).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Auto-switch' })).toBeTruthy();
  });

  it('gives a viewer the read-only list and no add or API keys link', async () => {
    stubPage('viewer');
    await renderPage();
    expect(
      screen.getByText(
        'Only an owner or admin of this workspace can connect, change, or remove provider accounts.',
      ),
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Connect an account' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Rename' })).toBeNull();
    const nav = screen.getByRole('navigation', { name: 'Workspace' });
    expect(within(nav).queryByRole('link', { name: 'API keys' })).toBeNull();
    expect(within(nav).getByRole('link', { name: 'Connections' })).toBeTruthy();
  });

  it('gives a developer the read-only list while keeping the API keys link', async () => {
    stubPage('developer');
    await renderPage();
    expect(screen.queryByRole('button', { name: 'Connect an account' })).toBeNull();
    expect(screen.queryAllByRole('alert')).toHaveLength(0);
    const nav = screen.getByRole('navigation', { name: 'Workspace' });
    expect(within(nav).getByRole('link', { name: 'API keys' })).toBeTruthy();
  });

  it('still lists connections with unknown usage when the usage call fails', async () => {
    stubPage('owner');
    apiMocks.getConnectionsUsage.mockResolvedValue({
      ok: false,
      status: 503,
      message: 'Plan usage is temporarily unavailable.',
    });
    await renderPage();
    const paidRow = screen.getByText('Work key').closest('li')!;
    expect(within(paidRow).getByText('Plan usage: unknown')).toBeTruthy();
    expect(within(paidRow).getByText('Renews: unknown')).toBeTruthy();
  });

  it('shows the unavailable notice and hides add controls when connections are unavailable', async () => {
    stubPage('owner');
    apiMocks.getConnections.mockResolvedValue({
      ok: true,
      value: { connections: [], providers, available: false },
    });
    apiMocks.getConnectionsUsage.mockResolvedValue({
      ok: true,
      value: { connections: [] },
    });
    await renderPage();
    expect(
      screen.getByText('Connecting provider accounts is not set up on this server.'),
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Connect an account' })).toBeNull();
  });

  it('shows the problem notice when connections cannot be read', async () => {
    stubPage('owner');
    apiMocks.getConnections.mockResolvedValue({
      ok: false,
      status: 503,
      message: 'Heimdall is not answering. Try again soon.',
    });
    await renderPage();
    expect(screen.getByRole('heading', { name: 'Something went wrong' })).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toBe(
      'Heimdall is not answering. Try again soon.',
    );
  });
});

describe('when a plan ran out', () => {
  const plan: ConnectionWithUsage = {
    ...paid,
    supported: true,
    usage: snapshot({ state: 'exhausted', limit_reached: true }),
  };

  it('says so only when the server gives a time', () => {
    renderConnections({ connections: [plan] });
    expect(screen.queryByText(/Ran out/)).toBeNull();
    cleanup();
    renderConnections({
      connections: [
        { ...plan, usage: { ...plan.usage!, ran_out_at: '2026-12-25T10:00:00+00:00' } },
      ],
    });
    expect(screen.getByText(/Ran out: seen used up since/)).toBeTruthy();
  });
});
