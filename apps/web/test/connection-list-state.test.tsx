import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Connections } from '../src/components/workspace/connections';
import type { ConnectionWithUsage, ModelListState } from '../src/lib/workspace-api';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock('../src/lib/workspace-actions', () => ({}));

afterEach(cleanup);

function show(model_list: ModelListState | null) {
  const connection: ConnectionWithUsage = {
    id: 'c1',
    provider: 'openai',
    provider_name: 'OpenAI',
    description: 'd',
    paid_by: 'use',
    label: 'Work',
    ending: 'abcd',
    auto_switch: true,
    enabled: true,
    created_at: '2026-12-25T00:00:00+00:00',
    model_list,
  };
  render(
    <Connections
      workspace="w"
      connections={[connection]}
      providers={[]}
      available
      canManage={false}
    />,
  );
  return screen.queryByText(/^Model list:/);
}

const read = '2026-12-25T00:00:00+00:00';

describe('the model list line on a connection', () => {
  it('is absent when there is nothing to say', () => {
    expect(show(null)).toBeNull();
  });

  it('says when it was last read', () => {
    const line = show({ last_read: read, error: null, out_of_date: false });
    expect(line?.textContent).toMatch(/^Model list: last read .*2026.*\.$/);
    expect(line?.textContent).not.toContain('failed');
  });

  it('says a read failed in fixed words', () => {
    const line = show({ last_read: null, error: 'key_refused', out_of_date: false });
    expect(line?.textContent).toBe(
      'Model list: not read yet. The last try failed: the provider refused the key.',
    );
  });

  it('says out of date', () => {
    const line = show({ last_read: read, error: 'unreachable', out_of_date: true });
    expect(line?.textContent).toMatch(/^Model list: out of date, last read /);
    expect(line?.textContent).toContain('the provider could not be reached');
  });
});
