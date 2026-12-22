import { describe, expect, it } from 'vitest';
import { presentInvocation } from '../src/lib/invocation-presentation';

describe('JSON playground completion evidence', () => {
  const prefix = { kind: 'text', delta: 'Delivered prefix' };
  it('requires a successful native finish even when the envelope says completed', () => {
    expect(
      presentInvocation({
        status: 'completed',
        events: [prefix, { kind: 'finish', reason: 'completed' }],
      }).ok,
    ).toBe(true);
    for (const reason of ['truncated', 'filtered', 'cancelled', 'error']) {
      const result = presentInvocation({
        status: 'completed',
        events: [prefix, { kind: 'finish', reason }],
      });
      expect(result).toMatchObject({ ok: false, status: 'incomplete', text: 'Delivered prefix' });
      expect(result.message).toContain(reason);
    }
  });
  it('preserves interrupted output without pretending a completed finish overrides it', () => {
    expect(
      presentInvocation({
        status: 'interrupted',
        events: [prefix, { kind: 'finish', reason: 'completed' }],
      }),
    ).toMatchObject({
      ok: false,
      status: 'interrupted',
      uncertain: true,
      text: 'Delivered prefix',
    });
  });
  it.each([
    null,
    [],
    {},
    { status: 'something-new' },
    { status: 'completed', events: [null, prefix] },
  ])('does not invent success for %j', (value) => {
    expect(presentInvocation(value).ok).toBe(false);
  });
});
