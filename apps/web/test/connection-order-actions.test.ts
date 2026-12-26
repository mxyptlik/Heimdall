import { beforeEach, describe, expect, it, vi } from 'vitest';
import { reorderConnections, setModelOff } from '../src/lib/workspace-actions';
import { goneFrom } from '../src/lib/workspace-words';

const api = vi.hoisted(() => vi.fn());
const revalidatePath = vi.hoisted(() => vi.fn());
vi.mock('../src/lib/workspace-api', () => ({ api }));
vi.mock('next/cache', () => ({ revalidatePath }));
vi.mock('next/headers', () => ({ cookies: vi.fn(), headers: vi.fn() }));
vi.mock('next/navigation', () => ({ redirect: vi.fn() }));

const form = (fields: Record<string, string>) => {
  const made = new FormData();
  for (const [name, value] of Object.entries(fields)) made.set(name, value);
  return made;
};

beforeEach(() => {
  api.mockReset().mockResolvedValue({ ok: true, value: {} });
  revalidatePath.mockReset();
});

describe('connection actions', () => {
  it('puts the whole order', async () => {
    await reorderConnections(null, form({ workspace: 'w1', order: 'b,a' }));
    expect(api).toHaveBeenCalledWith('/v1/workspaces/w1/connections/order', 'PUT', {
      connection_ids: ['b', 'a'],
    });
  });

  it('says which order it saw, where an older server ignores it', async () => {
    await reorderConnections(null, form({ workspace: 'w1', order: 'b,a', seen: 'a,b' }));
    expect(api).toHaveBeenCalledWith('/v1/workspaces/w1/connections/order?seen=a&seen=b', 'PUT', {
      connection_ids: ['b', 'a'],
    });
  });

  it('reads the list again when an order is refused', async () => {
    api.mockResolvedValue({ ok: false, status: 404, message: 'There is no such connection.' });
    const result = await reorderConnections(null, form({ workspace: 'w1', order: 'b,a' }));
    expect(result).toEqual({ ok: false, message: 'There is no such connection.' });
    expect(revalidatePath).toHaveBeenCalled();
  });

  it('reads the list again when a model switch is refused', async () => {
    api.mockResolvedValue({ ok: false, status: 404, message: 'There is no such connection.' });
    await setModelOff(null, form({ workspace: 'w1', connection: 'c1', model: 'm/x', off: 'true' }));
    expect(revalidatePath).toHaveBeenCalled();
  });

  it('puts one model off or on', async () => {
    await setModelOff(null, form({ workspace: 'w1', connection: 'c1', model: 'm/x', off: 'true' }));
    expect(api).toHaveBeenCalledWith('/v1/workspaces/w1/connections/c1/models-off', 'PUT', {
      model: 'm/x',
      off: true,
    });
  });
});

describe('gone models', () => {
  it('are those the catalog lacks', () => {
    expect(goneFrom(['a', 'b', 'c'], ['a', 'c'])).toEqual(['b']);
  });

  it('are not guessed without a catalog', () => {
    expect(goneFrom(['a'], [])).toEqual([]);
  });
});
