import { afterEach, describe, expect, it, vi } from 'vitest';
import { importToolsAction } from '../src/lib/console-actions';

vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('../src/lib/console-session', () => ({
  getConsoleSession: async () => ({
    cookieHeader: 'fixture-only',
    context: { csrfToken: 'fixture-csrf' },
  }),
}));
afterEach(() => vi.unstubAllGlobals());
function form(tools: unknown) {
  const data = new FormData();
  data.set('workspaceId', 'workspace/test');
  data.set('document', JSON.stringify(tools));
  return data;
}
describe('tool import through the actual authenticated server action', () => {
  it('preserves the exported schema, nullable scope and bundle fields', async () => {
    const fetcher = vi.fn(async () => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetcher);
    const inputSchema = {
      type: 'object',
      properties: { query: { type: 'string' } },
      required: ['query'],
    };
    const result = await importToolsAction(
      null,
      form({
        version: 1,
        tools: [
          {
            toolId: 'search',
            version: 'v1',
            description: 'Search',
            inputSchema,
            bundle: null,
            applicationId: 'app-fixture',
            sideEffect: 'read',
            essential: true,
          },
        ],
      }),
    );
    expect(result.ok).toBe(true);
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toContain('workspace%2Ftest/tools');
    expect(JSON.parse(String(init.body))).toMatchObject({
      inputSchema,
      bundle: null,
      applicationId: 'app-fixture',
      essential: true,
    });
    expect(init.headers).toMatchObject({ cookie: 'fixture-only', 'x-csrf-token': 'fixture-csrf' });
  });
  it('reports partial imports and never claims a transaction', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response('{}'))
        .mockResolvedValueOnce(new Response('{"error":{"message":"duplicate"}}', { status: 409 })),
    );
    const result = await importToolsAction(
      null,
      form({ version: 1, tools: [null, { toolId: 'one' }, { toolId: 'two' }] }),
    );
    expect(result).toEqual({ ok: false, message: expect.stringContaining('Imported 1; 2 failed') });
  });
  it.each([null, {}, { version: 2, tools: [] }])(
    'rejects a malformed envelope before calling the gateway: %j',
    async (document) => {
      const fetcher = vi.fn();
      vi.stubGlobal('fetch', fetcher);
      expect((await importToolsAction(null, form(document))).ok).toBe(false);
      expect(fetcher).not.toHaveBeenCalled();
    },
  );
});
