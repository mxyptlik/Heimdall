import { beforeEach, describe, expect, it, vi } from 'vitest';
import { modelCount } from '../src/lib/model-count';
import { setRouting } from '../src/lib/workspace-actions';

const server = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('../src/lib/workspace-api', async (original) => ({
  ...(await original<object>()),
  api: server.api,
}));

function saving(value: object) {
  server.api.mockResolvedValue({ ok: true, value });
  const data = new FormData();
  for (const [name, each] of Object.entries({ workspace: 'w', setting: 'balanced', scope: 'any' }))
    data.set(name, each);
  return setRouting(null, data);
}

describe('saying at save time that there is no backup', () => {
  beforeEach(() => server.api.mockReset());

  it('says what the server says instead of how many models there are', async () => {
    const warnings = [{ code: 'NO_BACKUP_NOW', message: 'Only 1 can be served here now.' }];
    const result = await saving({ models_left: 2, warnings });
    expect(result).toEqual({ ok: true, message: 'Saved. Only 1 can be served here now.' });
  });

  it('keeps the old message with a server that says nothing about it', async () => {
    for (const value of [{ models_left: 2 }, { models_left: 2, warnings: [] }]) {
      expect((await saving(value)).message).toBe('Saved. Heimdall can choose from 2 models.');
    }
  });
});

describe('counting models in words', () => {
  beforeEach(() => server.api.mockReset());

  it('says "1 model", not "1 models"', async () => {
    expect((await saving({ models_left: 1, warnings: [] })).message).toBe(
      'Saved. Heimdall can choose from 1 model.',
    );
    expect(modelCount(0)).toBe('0 models');
    expect(modelCount(1)).toBe('1 model');
    expect(modelCount(305)).toBe('305 models');
  });
});
