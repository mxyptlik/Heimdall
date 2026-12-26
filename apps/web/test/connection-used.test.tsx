import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ConnectionUsed, SwitchedHere } from '../src/components/workspace/connection-used';
import type { ConnectionsData, Receipt, Usage } from '../src/lib/workspace-api';
import { USAGE_BY, usageGroupName } from '../src/lib/workspace-words';

afterEach(cleanup);

type Attempt = Receipt['attempts'][number];
const attempt = (more: Partial<Attempt>): Attempt => ({
  model: 'maker/model',
  served_model: null,
  state: 'settled',
  held: '0',
  cost: '0',
  input_tokens: 1,
  output_tokens: 1,
  cache_read_tokens: 0,
  connection_id: 'b',
  connection_provider: 'openrouter',
  connection_fallback: false,
  why: 'Chose this connection because you named it.',
  fallback_why: null,
  ...more,
});
const known = {
  connections: [
    { id: 'a', label: 'My plan', provider_name: 'OpenCode Go' },
    { id: 'b', label: 'Paid', provider_name: 'OpenRouter' },
  ],
  providers: [{ id: 'openrouter', name: 'OpenRouter' }],
} as unknown as ConnectionsData;
const shown = (attempts: Attempt[], names: ConnectionsData | null = known, succeeded = true) =>
  render(<ConnectionUsed attempts={attempts} known={names} succeeded={succeeded} />).container
    .textContent;

describe('the connection on a receipt', () => {
  it('names the connection and gives the server’s reason, with no switch', () => {
    const text = shown([attempt({})]);
    expect(text).toContain('Answered through: Paid (OpenRouter).');
    expect(text).toContain('because you named it.');
    expect(text).not.toContain('Switched');
  });

  it('says from which to which connection, and why, when it switched', () => {
    const why = 'A plan ran out, so this request was sent through a paid connection.';
    const text = shown([
      attempt({ connection_id: 'a', connection_provider: 'opencode-go', state: 'released' }),
      attempt({ connection_fallback: true, fallback_why: why }),
    ]);
    expect(text).toContain('Switched from My plan (OpenCode Go) to Paid (OpenRouter).');
    expect(text).toContain(why);
  });

  it('gives a neutral reason, not how it was picked, for an unflagged switch', () => {
    const text = shown(
      [attempt({ connection_id: 'a', why: null }), attempt({ why: null })],
      known,
      false,
    );
    expect(text).toBe(
      'Which connection?Last tried: Paid (OpenRouter).Switched from My plan (OpenCode Go) to Paid (OpenRouter).An earlier connection did not serve this request, so another was tried.',
    );
    cleanup();
    const why = 'Chose this connection because it is the cheapest paid-by-use one.';
    expect(shown([attempt({ connection_id: 'a' }), attempt({ why })])).not.toContain('cheapest');
  });

  it('shows a switch made before the first try', () => {
    expect(shown([attempt({ connection_fallback: true })])).toContain(
      'Switched to Paid (OpenRouter).',
    );
  });

  it('falls back to the provider for a removed connection or an unread list', () => {
    expect(shown([attempt({ connection_id: 'gone' })])).toContain('through: OpenRouter.');
    cleanup();
    expect(shown([attempt({})], null)).toContain('through: openrouter.');
  });

  it('shows nothing for a call with no connection recorded', () => {
    expect(shown([attempt({ connection_id: null, connection_provider: null })])).toBe('');
    expect(shown([])).toBe('');
  });
});

describe('the connection on the usage list', () => {
  const group: Usage['groups'][number] = {
    id: 'b',
    name: 'Paid',
    requests: 3,
    failed: 0,
    cost: '1',
    input_tokens: 1,
    output_tokens: 1,
  };

  it('can be split by connection', () => {
    expect(USAGE_BY['connection']?.name).toBe('Connection');
    expect(usageGroupName('connection', group)).toBe('Paid');
    expect(usageGroupName('connection', { ...group, id: null })).toBe('No connection recorded');
  });

  it('says how many requests were switched and why', () => {
    render(
      <SwitchedHere
        by="connection"
        group={{ ...group, fallback_requests: 2, fallback_why: 'Because.' }}
      />,
    );
    expect(screen.getByText('2 requests were switched to this connection. Because.')).toBeTruthy();
  });

  it.each(['model', 'key', 'person', 'task'])('says nothing when split by %s', (by) => {
    const { container } = render(
      <SwitchedHere by={by} group={{ ...group, fallback_requests: 2 }} />,
    );
    expect(container.textContent).toBe('');
  });

  it('says nothing when none were switched', () => {
    const { container } = render(
      <SwitchedHere by="connection" group={{ ...group, fallback_requests: 0 }} />,
    );
    expect(container.textContent).toBe('');
  });
});
