import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ConnectionControlsPrototype } from '../src/components/workspace/connection-controls-prototype';
import { ModelTree } from '../src/components/workspace/model-tree';
import { ProviderControls } from '../src/components/workspace/provider-controls';
import {
  CONNECTION_ERRORS,
  FIXTURE_CONNECTIONS,
  FIXTURE_MODELS,
  FIXTURE_PROVIDERS,
  MODEL_ERRORS,
  PAID_AUTO_SWITCH_WORDING,
  READ_ONLY_NOTE,
  STICKY_CONNECTION_HELP,
  type ConnectionPolicy,
  type ConnectionProfile,
  type ModelPolicy,
} from '../src/lib/connection-controls';

afterEach(cleanup);

const AUTO_SWITCH_WORDING =
  'When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings.';

const onlyModels: ModelPolicy = { model_mode: 'only', models: [], pinned_model: null };

const autoConnections: ConnectionPolicy = {
  provider_mode: 'auto',
  allowed_providers: [],
  allowed_connections: [],
  preferred_connection: null,
  sticky_connection: true,
};

describe('model tree', () => {
  it('tri-states maker and family checkboxes and requires at least one model', async () => {
    const user = userEvent.setup();
    render(<ModelTree models={FIXTURE_MODELS} defaultValue={onlyModels} />);

    expect(screen.getByRole('group', { name: 'Which models may Heimdall use?' })).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Model tree' })).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toBe(MODEL_ERRORS.needModels);
    expect(screen.getByRole('alert').textContent).toBe('Choose at least one model, or use Auto.');

    const anthropic = screen.getByRole<HTMLInputElement>('checkbox', { name: 'Anthropic maker' });
    const claude4 = screen.getByRole<HTMLInputElement>('checkbox', { name: 'Claude 4 family' });
    const sonnet = screen.getByRole<HTMLInputElement>('checkbox', { name: 'Claude Sonnet 4' });
    const opus = screen.getByRole<HTMLInputElement>('checkbox', { name: 'Claude Opus 4' });

    await user.click(sonnet);
    expect(sonnet.checked).toBe(true);
    expect(claude4.indeterminate).toBe(true);
    expect(claude4.getAttribute('aria-checked')).toBe('mixed');
    expect(anthropic.indeterminate).toBe(true);
    expect(anthropic.getAttribute('aria-checked')).toBe('mixed');
    expect(screen.queryByRole('alert')).toBeNull();

    await user.click(claude4);
    expect(sonnet.checked).toBe(true);
    expect(opus.checked).toBe(true);
    expect(claude4.checked).toBe(true);
    expect(claude4.indeterminate).toBe(false);
    expect(anthropic.getAttribute('aria-checked')).toBe('mixed');

    await user.click(anthropic);
    expect(
      screen.getByRole<HTMLInputElement>('checkbox', { name: 'Claude 3.7 Sonnet' }).checked,
    ).toBe(true);
    expect(anthropic.checked).toBe(true);
    expect(anthropic.indeterminate).toBe(false);
    expect(screen.getByRole('status').textContent).toBe(
      'Only these models (3): Claude Sonnet 4, Claude Opus 4, Claude 3.7 Sonnet.',
    );

    await user.click(anthropic);
    expect(sonnet.checked).toBe(false);
    expect(opus.checked).toBe(false);
    expect(anthropic.checked).toBe(false);
    expect(anthropic.indeterminate).toBe(false);
    expect(screen.getByRole('alert').textContent).toBe(MODEL_ERRORS.needModels);
  });

  it('switches between all four model modes and keeps selections', async () => {
    const user = userEvent.setup();
    const changes = vi.fn();
    const start: ModelPolicy = {
      model_mode: 'auto',
      models: ['openai/gpt-5'],
      pinned_model: 'anthropic/claude-sonnet-4',
    };
    render(<ModelTree models={FIXTURE_MODELS} defaultValue={start} onChange={changes} />);

    expect(screen.queryByRole('checkbox', { name: 'Anthropic maker' })).toBeNull();
    expect(screen.getByRole('status').textContent).toBe('Auto: any allowed model may be used.');
    expect(screen.getByRole<HTMLInputElement>('radio', { name: 'Auto' }).checked).toBe(true);
    expect(screen.queryByRole('alert')).toBeNull();

    await user.click(screen.getByRole('radio', { name: 'Only these models' }));
    expect(screen.getByRole('checkbox', { name: 'Anthropic maker' })).toBeTruthy();
    expect(screen.getByRole<HTMLInputElement>('checkbox', { name: 'GPT-5' }).checked).toBe(true);
    expect(screen.getByRole('status').textContent).toBe('Only these models (1): GPT-5.');
    expect(changes).toHaveBeenLastCalledWith({
      model_mode: 'only',
      models: ['openai/gpt-5'],
      pinned_model: 'anthropic/claude-sonnet-4',
    });

    await user.click(screen.getByRole('checkbox', { name: 'GPT-5 mini' }));
    expect(screen.getByRole('status').textContent).toBe(
      'Only these models (2): GPT-5, GPT-5 mini.',
    );

    await user.click(screen.getByRole('radio', { name: 'Stick to this set' }));
    expect(screen.getByRole('status').textContent).toBe(
      'Stick to this set (2): GPT-5, GPT-5 mini.',
    );

    await user.click(screen.getByRole('radio', { name: 'Stick to one model' }));
    expect(screen.queryByRole('checkbox', { name: 'Anthropic maker' })).toBeNull();
    expect(
      screen.getByRole<HTMLSelectElement>('combobox', { name: 'Model to stick to' }).value,
    ).toBe('anthropic/claude-sonnet-4');
    expect(screen.getByRole('status').textContent).toBe('Stuck to Claude Sonnet 4.');

    await user.click(screen.getByRole('radio', { name: 'Auto' }));
    expect(screen.queryByRole('checkbox', { name: 'Anthropic maker' })).toBeNull();
    expect(screen.getByRole('status').textContent).toBe('Auto: any allowed model may be used.');
  });

  it('pins one exact model by id and validates an empty pin', async () => {
    const user = userEvent.setup();
    const changes: ModelPolicy[] = [];
    render(
      <ModelTree
        models={FIXTURE_MODELS}
        defaultValue={{ model_mode: 'one', models: [], pinned_model: null }}
        onChange={(policy) => changes.push(policy)}
      />,
    );

    expect(screen.getByRole('alert').textContent).toBe(MODEL_ERRORS.needPinned);
    expect(MODEL_ERRORS.needPinned).toBe('Choose one model to stick to.');
    const select = screen.getByRole<HTMLSelectElement>('combobox', {
      name: 'Model to stick to',
    });
    await user.selectOptions(select, 'google/gemini-2.5-flash');

    expect(changes.at(-1)).toEqual({
      model_mode: 'one',
      models: [],
      pinned_model: 'google/gemini-2.5-flash',
    });
    expect(screen.getByRole('status').textContent).toBe('Stuck to Gemini 2.5 Flash.');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('filters the tree, keeps the full-group count, and works by keyboard', async () => {
    const user = userEvent.setup();
    const changes: ModelPolicy[] = [];
    render(
      <ModelTree
        models={FIXTURE_MODELS}
        defaultValue={onlyModels}
        onChange={(policy) => changes.push(policy)}
      />,
    );

    await user.type(screen.getByRole('searchbox', { name: 'Search models' }), 'gemini');
    expect(screen.queryByRole('checkbox', { name: 'Anthropic maker' })).toBeNull();
    expect(screen.getByRole('checkbox', { name: 'Google maker' })).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: 'Gemini 2.5 Pro' })).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: 'Gemini 2.5 Flash' })).toBeTruthy();

    const google = screen.getByRole<HTMLInputElement>('checkbox', { name: 'Google maker' });
    google.focus();
    expect(document.activeElement).toBe(google);
    await user.keyboard(' ');
    expect(google.checked).toBe(true);
    expect(changes.at(-1)?.models).toEqual(['google/gemini-2.5-pro', 'google/gemini-2.5-flash']);

    const search = screen.getByRole('searchbox', { name: 'Search models' });
    await user.clear(search);
    await user.type(search, 'nothing matches this');
    expect(screen.getByText('No model matches.')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe(
      'Only these models (2): Gemini 2.5 Pro, Gemini 2.5 Flash.',
    );
  });

  it('keeps values readable but disables every control in read-only mode', async () => {
    const user = userEvent.setup();
    const changes = vi.fn();
    render(
      <ModelTree
        models={FIXTURE_MODELS}
        readOnly
        defaultValue={{ model_mode: 'only', models: ['openai/gpt-5'], pinned_model: null }}
        onChange={changes}
      />,
    );

    expect(screen.getByText(READ_ONLY_NOTE)).toBeTruthy();
    for (const control of screen.getAllByRole('radio')) {
      expect((control as HTMLInputElement).disabled).toBe(true);
    }
    for (const control of screen.getAllByRole('checkbox')) {
      expect((control as HTMLInputElement).disabled).toBe(true);
    }
    const gpt5 = screen.getByRole<HTMLInputElement>('checkbox', { name: 'GPT-5' });
    await user.click(gpt5);
    expect(gpt5.checked).toBe(true);
    expect(changes).not.toHaveBeenCalled();
  });

  it('explains an empty model list', () => {
    render(<ModelTree models={[]} defaultValue={onlyModels} />);
    expect(screen.getByText('No models are available yet.')).toBeTruthy();
  });
});

describe('provider and connection controls', () => {
  it('selects both OpenCode Go and OpenCode Zen when Only OpenCode is chosen', async () => {
    const user = userEvent.setup();
    const changes: ConnectionPolicy[] = [];
    render(
      <ProviderControls
        providers={FIXTURE_PROVIDERS}
        connections={FIXTURE_CONNECTIONS}
        defaultValue={autoConnections}
        onChange={(policy) => changes.push(policy)}
      />,
    );

    expect(screen.getByRole('group', { name: 'Where may Heimdall run models?' })).toBeTruthy();
    expect(
      screen.getByRole<HTMLInputElement>('radio', { name: 'Let Heimdall choose' }).checked,
    ).toBe(true);
    expect(screen.getByRole('status').textContent).toBe(
      'Let Heimdall choose any enabled connection.',
    );

    await user.click(screen.getByRole('radio', { name: 'Only use these connections' }));
    expect(screen.getByRole('alert').textContent).toBe(CONNECTION_ERRORS.needConnections);
    expect(CONNECTION_ERRORS.needConnections).toBe(
      'Choose at least one connection, or let Heimdall choose.',
    );

    const opencode = screen.getByRole<HTMLInputElement>('checkbox', { name: 'OpenCode provider' });
    await user.click(opencode);
    const go = screen.getByRole<HTMLInputElement>('checkbox', { name: 'OpenCode Go' });
    const zen = screen.getByRole<HTMLInputElement>('checkbox', { name: 'OpenCode Zen' });
    expect(go.checked).toBe(true);
    expect(zen.checked).toBe(true);
    expect(
      screen.getByRole<HTMLInputElement>('checkbox', { name: 'OpenAI provider' }).checked,
    ).toBe(false);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(changes.at(-1)).toEqual({
      provider_mode: 'only',
      allowed_providers: ['opencode'],
      allowed_connections: ['conn_opencode_go', 'conn_opencode_zen'],
      preferred_connection: null,
      sticky_connection: true,
    });
    expect(screen.getByRole('status').textContent).toBe(
      'Only use these connections (2): OpenCode Go, OpenCode Zen (providers: opencode).',
    );

    await user.click(go);
    expect(go.checked).toBe(false);
    expect(opencode.indeterminate).toBe(true);
    expect(changes.at(-1)?.allowed_providers).toEqual([]);
    expect(changes.at(-1)?.allowed_connections).toEqual(['conn_opencode_zen']);

    await user.click(zen);
    expect(screen.getByRole('alert').textContent).toBe(CONNECTION_ERRORS.needConnections);

    await user.click(opencode);
    expect(go.checked).toBe(true);
    expect(zen.checked).toBe(true);
    expect(changes.at(-1)?.allowed_providers).toEqual(['opencode']);
  });

  it('prefers one connection softly and keeps the preferred choice across modes', async () => {
    const user = userEvent.setup();
    const changes: ConnectionPolicy[] = [];
    render(
      <ProviderControls
        providers={FIXTURE_PROVIDERS}
        connections={FIXTURE_CONNECTIONS}
        defaultValue={autoConnections}
        onChange={(policy) => changes.push(policy)}
      />,
    );

    await user.click(screen.getByRole('radio', { name: 'Prefer this connection' }));
    expect(screen.getByRole('alert').textContent).toBe(CONNECTION_ERRORS.needPreference);
    expect(CONNECTION_ERRORS.needPreference).toBe(
      'Choose a connection to prefer, or let Heimdall choose.',
    );
    const select = screen.getByRole<HTMLSelectElement>('combobox', {
      name: 'Connection to prefer',
    });
    await user.selectOptions(select, 'conn_opencode_go');

    expect(changes.at(-1)?.preferred_connection).toBe('conn_opencode_go');
    expect(changes.at(-1)?.allowed_connections).toEqual([]);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('status').textContent).toBe(
      'Prefer OpenCode Go; other enabled connections may be used if it cannot serve the request.',
    );

    await user.selectOptions(select, 'conn_opencode_zen');
    expect(changes.at(-1)?.preferred_connection).toBe('conn_opencode_zen');

    await user.click(screen.getByRole('radio', { name: 'Only use these connections' }));
    expect(changes.at(-1)?.preferred_connection).toBe('conn_opencode_zen');
    expect(screen.getByRole('alert').textContent).toBe(CONNECTION_ERRORS.needConnections);
  });

  it('shows the exact paid auto-switch wording and controls each connection', async () => {
    const user = userEvent.setup();
    const connectionChanges: (readonly ConnectionProfile[])[] = [];
    const policyChanges: ConnectionPolicy[] = [];
    render(
      <ProviderControls
        providers={FIXTURE_PROVIDERS}
        connections={FIXTURE_CONNECTIONS}
        defaultValue={autoConnections}
        onChange={(policy) => policyChanges.push(policy)}
        onConnectionsChange={(next) => connectionChanges.push(next)}
      />,
    );

    expect(PAID_AUTO_SWITCH_WORDING).toBe(AUTO_SWITCH_WORDING);
    const paid = FIXTURE_CONNECTIONS.filter((connection) => connection.paid);
    expect(screen.getAllByText(AUTO_SWITCH_WORDING)).toHaveLength(paid.length);
    const opencode = screen.getByRole('region', { name: 'OpenCode connections' });
    expect(within(opencode).getAllByText(AUTO_SWITCH_WORDING)).toHaveLength(1);

    expect(screen.queryByRole('checkbox', { name: 'Auto-switch for OpenCode Go' })).toBeNull();
    const zenAuto = screen.getByRole<HTMLInputElement>('checkbox', {
      name: 'Auto-switch for OpenCode Zen',
    });
    expect(zenAuto.checked).toBe(true);
    await user.click(zenAuto);
    expect(
      connectionChanges.at(-1)?.find((connection) => connection.id === 'conn_opencode_zen')
        ?.auto_switch,
    ).toBe(false);

    const goEnabled = screen.getByRole<HTMLInputElement>('checkbox', {
      name: 'Enable OpenCode Go',
    });
    expect(goEnabled.checked).toBe(true);
    await user.click(goEnabled);
    expect(
      connectionChanges.at(-1)?.find((connection) => connection.id === 'conn_opencode_go')?.enabled,
    ).toBe(false);
    expect(within(opencode).getByText('Turned off')).toBeTruthy();

    const sticky = screen.getByRole<HTMLInputElement>('checkbox', {
      name: 'Keep each conversation on one connection',
    });
    expect(sticky.checked).toBe(true);
    expect(screen.getByText(STICKY_CONNECTION_HELP)).toBeTruthy();
    expect(within(opencode).getByText('ending 42a1')).toBeTruthy();
    await user.click(sticky);
    expect(policyChanges.at(-1)?.sticky_connection).toBe(false);
  });

  it('disables connection controls in read-only mode', async () => {
    const user = userEvent.setup();
    render(
      <ProviderControls
        providers={FIXTURE_PROVIDERS}
        connections={FIXTURE_CONNECTIONS}
        defaultValue={autoConnections}
        readOnly
      />,
    );

    expect(screen.getByText(READ_ONLY_NOTE)).toBeTruthy();
    for (const control of screen.getAllByRole('radio')) {
      expect((control as HTMLInputElement).disabled).toBe(true);
    }
    for (const control of screen.getAllByRole('checkbox')) {
      expect((control as HTMLInputElement).disabled).toBe(true);
    }
    const sticky = screen.getByRole<HTMLInputElement>('checkbox', {
      name: 'Keep each conversation on one connection',
    });
    await user.click(sticky);
    expect(sticky.checked).toBe(true);
  });

  it('explains empty provider and connection lists', () => {
    render(<ProviderControls providers={[]} connections={[]} />);
    expect(
      screen.getByText('No providers are connected yet. Connect an account to use models.'),
    ).toBeTruthy();
  });
});

describe('composed prototype', () => {
  it('shows the resulting policy live as choices change', async () => {
    const user = userEvent.setup();
    render(<ConnectionControlsPrototype />);
    const summary = screen.getByRole('region', { name: 'Resulting policy' });

    expect(within(summary).getByText('Auto: any allowed model may be used.')).toBeTruthy();
    expect(within(summary).getByText('Let Heimdall choose any enabled connection.')).toBeTruthy();

    await user.click(screen.getByRole('radio', { name: 'Only these models' }));
    await user.click(screen.getByRole('checkbox', { name: 'Claude Sonnet 4' }));
    await user.click(screen.getByRole('radio', { name: 'Only use these connections' }));
    await user.click(screen.getByRole('checkbox', { name: 'OpenCode provider' }));

    expect(within(summary).getByText('Only these models (1): Claude Sonnet 4.')).toBeTruthy();
    expect(
      within(summary).getByText(
        'Only use these connections (2): OpenCode Go, OpenCode Zen (providers: opencode).',
      ),
    ).toBeTruthy();

    await user.click(screen.getByRole('checkbox', { name: 'Auto-switch for OpenCode Zen' }));
    const json = JSON.parse(screen.getByLabelText('Policy JSON').textContent ?? '{}') as {
      models: string[];
      allowed_providers: string[];
      allowed_connections: string[];
      connections: { id: string; auto_switch: boolean }[];
    };
    expect(json.models).toEqual(['anthropic/claude-sonnet-4']);
    expect(json.allowed_providers).toEqual(['opencode']);
    expect(json.allowed_connections).toEqual(['conn_opencode_go', 'conn_opencode_zen']);
    expect(json.connections.find((each) => each.id === 'conn_opencode_zen')?.auto_switch).toBe(
      false,
    );
  });
});
