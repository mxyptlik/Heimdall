import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TOOLS } from '../src/components/workspace/connect';
import { FormDialog } from '../src/components/workspace/form-dialog';
import { ModelPicker } from '../src/components/workspace/model-list';
import { Toaster } from '../src/components/workspace/toast';
import { UsageChart } from '../src/components/workspace/usage-chart';
import { RoutingForm } from '../src/components/workspace/routing-form';
import { DeleteWorkspace } from '../src/components/workspace/delete-dialogs';
import type { Routing, Usage } from '../src/lib/workspace-api';
import { reasonText, stepName, usageGroupName } from '../src/lib/workspace-words';

const push = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const model = (at: number) => ({
  id: `maker/model-${at}`,
  name: `Model ${at}`,
  maker: 'maker',
  released: null,
  input_usd_per_million: at,
  output_usd_per_million: at * 2,
  context_tokens: 1000,
  can: ['tools'],
});
type User = ReturnType<typeof userEvent.setup>;
const ALL = Array.from({ length: 120 }, (_, at) => model(at));

describe('the model picker', () => {
  const asked: URLSearchParams[] = [];
  beforeEach(() => {
    asked.length = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        const query = new URL(url, 'https://heimdall.example').searchParams;
        asked.push(query);
        const offset = Number(query.get('offset'));
        const found = ALL.filter((each) => each.id.includes(query.get('search') ?? ''));
        const next = offset + 50 < found.length ? offset + 50 : null;
        const body = { models: found.slice(offset, offset + 50), total: found.length, next };
        return new Response(JSON.stringify(body));
      }),
    );
  });
  const picked = () => document.querySelector<HTMLInputElement>('input[name=models]')!.value;

  it('lists models 50 at a time and sends the ones that are ticked', async () => {
    const user = userEvent.setup();
    render(<ModelPicker name="models" label="Allowed models" initial={['old/gone']} />);
    await user.click(await screen.findByRole('checkbox', { name: 'Model 7' }));
    expect(picked()).toBe('old/gone\nmaker/model-7');
    expect(screen.queryByRole('checkbox', { name: 'Model 60' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Show more' }));
    expect(await screen.findByRole('checkbox', { name: 'Model 60' })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Remove old/gone' }));
    expect(picked()).toBe('maker/model-7');
  });

  it('searches without losing what was ticked', async () => {
    const user = userEvent.setup();
    render(<ModelPicker name="models" label="Allowed models" initial={['maker/model-3']} />);
    await screen.findByRole('checkbox', { name: 'Model 3' });
    await user.type(screen.getByLabelText('Search models'), 'model-11');
    await waitFor(() => expect(screen.getByText(/^11 models/)).toBeTruthy());
    expect(asked.length).toBeLessThan(6); // it waits for a pause in the typing
    expect(picked()).toBe('maker/model-3');
  });

  const all = () => screen.getByRole<HTMLButtonElement>('button', { name: /^Select all shown/ });
  const ready = () => waitFor(() => expect(all().disabled).toBe(false));

  it('ticks everything the search shows, also pages not yet loaded, and keeps the rest', async () => {
    const user = userEvent.setup();
    render(<ModelPicker name="models" label="Allowed models" initial={['old/gone']} />);
    await user.type(screen.getByLabelText('Search models'), 'model-1');
    await waitFor(() => expect(screen.getByText(/^31 models/)).toBeTruthy());
    await ready();
    await user.click(all());
    const matches = ALL.map((each) => each.id).filter((id) => id.includes('model-1'));
    await waitFor(() => expect(picked()).toBe(['old/gone', ...matches].join('\n')));
  });

  it('follows every page, and a model released later is not ticked', async () => {
    const user = userEvent.setup();
    render(<ModelPicker name="models" label="Allowed models" initial={[]} />);
    await ready();
    await user.click(all());
    await waitFor(() => expect(picked().split('\n')).toHaveLength(120));
    ALL.unshift(model(500));
    try {
      await user.selectOptions(screen.getByLabelText('Show first'), 'name');
      const added = await screen.findByRole<HTMLInputElement>('checkbox', { name: 'Model 500' });
      expect(added.checked).toBe(false);
      expect(picked()).not.toContain('model-500');
    } finally {
      ALL.shift();
    }
  });

  it('ticks nothing when the list would pass 200 models', async () => {
    const user = userEvent.setup();
    const initial = Array.from({ length: 100 }, (_, at) => `old/${at}`);
    render(<ModelPicker name="models" label="Allowed models" initial={initial} />);
    await ready();
    await user.click(all());
    expect((await screen.findByRole('alert')).textContent).toContain('at most 200');
    expect(picked()).toBe(initial.join('\n'));
  });

  /** Keeps every "Select all shown" request waiting until `answer` is called. */
  const slow = () => {
    const usual = globalThis.fetch;
    const waiting: (() => void)[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        if (!url.includes('limit=')) return usual(url, init);
        return new Promise<Response>((resolve, reject) => {
          waiting.push(() => void usual(url, init).then(resolve));
          init?.signal?.addEventListener('abort', () => reject(new Error('aborted')));
        });
      }),
    );
    return {
      answer: async () => {
        // Each page asks for the next, so answer until nothing is waiting.
        do {
          await act(async () => {
            waiting.splice(0).forEach((each) => each());
            await new Promise((done) => setTimeout(done, 10));
          });
        } while (waiting.length);
      },
    };
  };
  const two = ['old/a', 'old/b'];
  const chosen = () => screen.getByText(/chosen\)/).closest('p')!;

  it.each([
    [
      'Clear all',
      (user: User) => user.click(screen.getByRole('button', { name: 'Clear all' })),
      '',
    ],
    [
      '×',
      (user: User) => user.click(screen.getByRole('button', { name: 'Remove old/a' })),
      'old/b',
    ],
    [
      'unticking',
      (user: User) => user.click(screen.getByRole('checkbox', { name: 'Model 1' })),
      'old/a\nold/b',
    ],
    ['search', (user: User) => user.type(screen.getByLabelText('Search models'), 'x'), null],
    ['a filter', (user: User) => user.click(screen.getByRole('checkbox', { name: 'Free' })), null],
    ['sort', (user: User) => user.selectOptions(screen.getByLabelText('Show first'), 'name'), null],
  ])('drops a selection still loading after %s', async (what, act_, left) => {
    const user = userEvent.setup();
    const held = slow();
    render(<ModelPicker name="models" label="Allowed models" initial={two} />);
    await ready();
    if (what === 'unticking') await user.click(screen.getByRole('checkbox', { name: 'Model 1' }));
    await user.click(all());
    expect(all().textContent).toBe('Selecting…');
    await act_(user);
    await held.answer();
    expect(all().textContent).toBe('Select all shown');
    expect(picked()).toBe(left ?? two.join('\n'));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('gives up rather than stay at "Selecting…"', async () => {
    slow();
    render(<ModelPicker name="models" label="Allowed models" initial={[]} />);
    await ready();
    vi.useFakeTimers();
    try {
      fireEvent.click(all());
      await act(() => vi.advanceTimersByTimeAsync(15_000));
      expect(all().textContent).toBe('Select all shown');
      expect(screen.getByRole('alert').textContent).toContain('none were ticked');
      expect(picked()).toBe('');
    } finally {
      vi.useRealTimers();
    }
  });

  it('names each button after its list and announces the count', async () => {
    render(<ModelPicker name="models" label="Never used" initial={[]} />);
    expect(screen.getByRole('button', { name: 'Select all shown: Never used' })).toBeTruthy();
    expect(chosen().getAttribute('aria-live')).toBe('polite');
  });

  it('cannot be saved while selecting, and the window then knows it changed', async () => {
    const user = userEvent.setup();
    const held = slow();
    const action = vi.fn(async () => ({ ok: true, message: 'Saved.' }));
    render(
      <Toaster>
        <FormDialog trigger="Edit" title="Edit key" submit="Save" action={action}>
          <ModelPicker name="models" label="Chosen models" initial={[]} />
        </FormDialog>
      </Toaster>,
    );
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    await ready();
    await user.click(all());
    const save = screen.getByRole<HTMLButtonElement>('button', { name: 'Save' });
    expect(save.disabled).toBe(true);
    await user.click(save);
    await user.type(screen.getByLabelText('Search models'), '{Enter}');
    expect(action).not.toHaveBeenCalled();
    await held.answer();
    await waitFor(() => expect(picked().split('\n')).toHaveLength(120));
    expect(save.disabled).toBe(false);
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
  });

  it.each(['Select all shown: Chosen models', 'Clear all', 'Remove old/a'])(
    'asks before closing after %s',
    async (button) => {
      const user = userEvent.setup();
      render(
        <Toaster>
          <FormDialog
            trigger="Edit"
            title="Edit key"
            submit="Save"
            action={async () => ({ ok: true, message: '' })}
          >
            <ModelPicker name="models" label="Chosen models" initial={two} />
          </FormDialog>
        </Toaster>,
      );
      await user.click(screen.getByRole('button', { name: 'Edit' }));
      await ready();
      await user.click(screen.getByRole('button', { name: button }));
      await waitFor(() => expect(picked()).not.toBe(two.join('\n')));
      await user.click(screen.getByRole('button', { name: 'Close this window' }));
      expect(screen.getByText('Close without saving?')).toBeTruthy();
    },
  );

  it('cannot save the model choices while selecting', async () => {
    const user = userEvent.setup();
    const held = slow();
    const saved = {
      version: '1',
      setting: 'balanced',
      models: ['old/a', 'old/b'],
      blocked: [],
      no_training: false,
    } as unknown as Routing;
    render(
      <Toaster>
        <RoutingForm workspace="w" saved={saved} />
      </Toaster>,
    );
    const button = () =>
      screen.getByRole<HTMLButtonElement>('button', { name: 'Select all shown: Allowed models' });
    await waitFor(() => expect(button().disabled).toBe(false));
    await user.click(button());
    const save = screen.getByRole<HTMLButtonElement>('button', { name: 'Save changes' });
    expect(save.disabled).toBe(true);
    await held.answer();
    await waitFor(() => expect(save.disabled).toBe(false));
  });

  it('says so when the list cannot be loaded', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('', { status: 503 })),
    );
    render(<ModelPicker name="models" label="Allowed models" initial={[]} />);
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});

describe('a form in a window', () => {
  const open = async (props: Partial<Parameters<typeof FormDialog>[0]>) => {
    const user = userEvent.setup();
    const action = vi.fn(async () => ({ ok: true, message: 'Saved.' }));
    render(
      <Toaster>
        <FormDialog trigger="Edit" title="Edit key" submit="Save" action={action} {...props}>
          <label htmlFor="name">Name</label>
          <input id="name" name="name" />
        </FormDialog>
      </Toaster>,
    );
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    return { user, action, dialog: () => screen.queryByRole('dialog') };
  };

  it('closes when saved and says so', async () => {
    const { user, dialog } = await open({});
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(dialog()).toBeNull());
    expect(screen.getByRole('status').textContent).toContain('Saved.');
  });

  it('keeps what was typed when the server says no', async () => {
    const { user, dialog } = await open({
      action: async () => ({ ok: false, message: 'That name is taken.' }),
    });
    await user.type(screen.getByLabelText('Name'), 'my agent');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect((await screen.findByRole('alert')).textContent).toBe('That name is taken.');
    expect(within(dialog()!).getByLabelText<HTMLInputElement>('Name').value).toBe('my agent');
  });

  it('asks before throwing away what was typed', async () => {
    const { user, dialog } = await open({});
    await user.type(screen.getByLabelText('Name'), 'x');
    fireEvent.mouseDown(dialog()!.parentElement!);
    await user.click(screen.getByRole('button', { name: 'Keep editing' }));
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', { name: 'Close it' }));
    expect(dialog()).toBeNull();
  });

  it('shows a new key until the person has saved it', async () => {
    const { user, dialog } = await open({
      action: async () => ({ ok: true, message: '', secret: 'hd-secret' }),
    });
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('hd-secret')).toBeTruthy();
    await user.keyboard('{Escape}');
    fireEvent.mouseDown(dialog()!.parentElement!);
    expect(dialog()).not.toBeNull();
    await user.click(screen.getByRole('button', { name: 'I have saved it' }));
    expect(dialog()).toBeNull();
    expect(document.body.innerHTML).not.toContain('hd-secret');
  });

  it('starts on the safe button when something would be lost', async () => {
    await open({ danger: true });
    expect(document.activeElement?.textContent).toBe('Cancel');
  });
});

describe('usage', () => {
  const none = { requests: 0, failed: 0, cost: '0.000000000', input_tokens: 0, output_tokens: 0 };
  const usage = (...costs: string[]): Usage => ({
    step: 'day',
    total: { ...none, requests: 3, cost: costs[0] ?? '0' },
    steps: costs.map((cost, at) => ({
      ...none,
      at: `2026-12-2${at}T00:00:00+00:00`,
      cost,
      requests: at,
    })),
    groups: [],
    groups_left_out: 0,
  });
  const heights = () =>
    [...document.querySelectorAll<HTMLElement>('.hd-chart-step > span')].map((b) => b.style.height);

  it('draws each bar in proportion and gives the numbers as a table', () => {
    render(<UsageChart usage={usage('2.000000000', '0.500000000', '0.000000000')} />);
    expect(heights()).toEqual(['100%', '25%', '0%']);
    const rows = within(document.querySelector('table')!).getAllByRole('row', { hidden: true });
    expect(rows[2]!.textContent).toBe('21 Dec10$0.50');
  });

  it('counts requests when everything was free', () => {
    render(<UsageChart usage={usage('0.000000000', '0.000000000', '0.000000000')} />);
    expect(screen.getByText('Requests each day')).toBeTruthy();
    expect(heights()).toEqual(['0%', '50%', '100%']);
  });

  it('names times in UTC, and parts the server has no name for', () => {
    expect(stepName('2026-12-01T00:00:00+00:00', 'month')).toBe('Dec 2026');
    const part = { ...none, id: null, name: null };
    expect(usageGroupName('model', part)).toBe('No model answered');
    expect(usageGroupName('model', { ...part, id: 'task-reader' })).toBe('Recognising tasks');
    expect(usageGroupName('task', { ...part, id: 'sql-hard', name: 'sql-hard' })).toBe('sql hard');
  });
});

describe('deleting', () => {
  it('names what is lost and starts on the safe button', async () => {
    const user = userEvent.setup();
    render(
      <Toaster>
        <DeleteWorkspace workspace="ws_1" name="Acme" />
      </Toaster>,
    );
    await user.click(screen.getByRole('button', { name: 'Delete workspace' }));
    expect(screen.getByRole('dialog').textContent).toContain('cannot be undone');
    expect(document.activeElement?.textContent).toBe('Cancel');
    expect(screen.getByLabelText(/type the workspace’s name: Acme/)).toHaveProperty(
      'required',
      true,
    );
  });
});

describe('what the screens say', () => {
  const api = join(__dirname, '..', '..', 'api');

  it('has a sentence for every reason the server can give', () => {
    const read = (name: string) =>
      readFileSync(join(api, 'src', 'heimdall_api', `${name}.py`), 'utf8');
    const find = (text: string, pattern: RegExp) =>
      [...text.matchAll(pattern)].map((found) => found[1]!);
    const router = read('routing') + read('live');
    const given = [
      ...find(router, /done\([^)]*?"([a-z_]+)", "(?:new|stayed|switched|locked)"/g),
      ...find(
        router,
        /(?:return|else) "((?!no_tools|no_json|too_|output_|switched|stayed)[a-z_]+)"/g,
      ),
      ...find(read('value'), /(?:reason = |else )"([a-z_]+)"/g),
      ...find(read('generate'), /"reason": "([a-z_]+)"/g),
      'named_by_caller',
    ];
    expect(given).toEqual(
      expect.arrayContaining(['best_value', 'no_task_given', 'tool_call_open', 'backup']),
    );
    for (const reason of given) expect(reasonText(reason), reason).not.toBeNull();
  });

  it('gives the same agent settings as the tested ones in the server guide', () => {
    const guide = readFileSync(join(api, 'README.md'), 'utf8').replaceAll('\r', '');
    const settings = (tool: string) =>
      TOOLS[tool]!.code('http://127.0.0.1:8080', 'your-heimdall-key');
    expect(guide).toContain(settings('claude-code'));
    expect(guide).toContain(settings('codex'));
    const shown = /```json\n(\{\n {2}"model": "heimdall[\s\S]*?)```/.exec(guide)![1]!;
    expect(JSON.parse(settings('opencode'))).toEqual(JSON.parse(shown));
  });
});
