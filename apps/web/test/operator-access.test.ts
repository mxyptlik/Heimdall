import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({
  cookies: async () => ({ getAll: () => [{ name: 'session', value: 'test-only' }] }),
}));
vi.mock('next/navigation', () => ({
  redirect: (location: string) => {
    throw new Error(`redirect:${location}`);
  },
}));
import { getOperatorAccess, getOperatorSession } from '../src/lib/operator-session';

beforeEach(() => vi.unstubAllGlobals());
describe('platform authority and recovery', () => {
  it.each([
    [401, 'unauthenticated'],
    [403, 'forbidden'],
    [503, 'unavailable'],
  ] as const)('distinguishes probe HTTP %s', async (status, state) => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response('{"email":"test@example.test"}'))
        .mockResolvedValueOnce(new Response('{}', { status })),
    );
    expect(await getOperatorAccess()).toEqual({ state });
  });
  it('sends a forbidden authenticated account to a permission explanation rather than sign-in', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response('{}'))
        .mockResolvedValueOnce(new Response('{}', { status: 403 })),
    );
    await expect(getOperatorSession()).rejects.toThrow(
      'redirect:/platform-access?reason=forbidden',
    );
  });
  it('does not grant authority when the service cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    expect(await getOperatorAccess()).toEqual({ state: 'unavailable' });
  });
});
