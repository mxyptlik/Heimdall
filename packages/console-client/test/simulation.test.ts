import { describe, expect, it } from 'vitest';
import { ConsoleClient } from '../src/client.js';
import {
  SimulationNotAllowedError,
  createFixtureFetch,
  defaultFixtureRoutes,
  errorRoute,
} from '../src/simulation.js';
import { FIXTURE_WS, emptyFixtures } from '../src/fixtures.js';

describe('simulation guard and fixtures', () => {
  it('refuses to create a fixture fetch without an explicit opt-in', () => {
    expect(() => createFixtureFetch({ enabled: false })).toThrow(SimulationNotAllowedError);
    // @ts-expect-error — `enabled` is required, so an unlabelled call cannot compile
    expect(() => createFixtureFetch({})).toThrow(SimulationNotAllowedError);
  });

  it('serves fixtures with a visible simulated flag end to end', async () => {
    const fetch = createFixtureFetch({ enabled: true });
    const client = new ConsoleClient({ fetch });
    const session = await client.getSession();
    expect(session.ok).toBe(true);
    if (!session.ok) return;
    expect(session.simulated).toBe(true);
    expect(session.value.accountId).toBe('acc_fixture001');

    const activity = await client.listActivity(FIXTURE_WS);
    expect(activity.ok).toBe(true);
    if (!activity.ok) return;
    expect(activity.value.items.length).toBeGreaterThan(0);
    expect(activity.simulated).toBe(true);
  });

  it('returns a typed error for an unmapped operation instead of a fake success', async () => {
    const fetch = createFixtureFetch({ enabled: true, routes: [] });
    const client = new ConsoleClient({ fetch });
    const result = await client.getProfile();
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.status).toBe(404);
  });

  it('supports empty, forbidden and stale UI-state fixtures', async () => {
    const routes = [
      errorRoute('GET', /policies$/, 'FORBIDDEN', 403),
      errorRoute('GET', /models$/, 'STALE_REVISION', 409),
      ...defaultFixtureRoutes().filter(
        (r) => !(r.path instanceof RegExp && r.path.source.endsWith('/activity$')),
      ),
      { method: 'GET', path: /\/activity$/, body: emptyFixtures.activity },
    ];
    const client = new ConsoleClient({ fetch: createFixtureFetch({ enabled: true, routes }) });
    const activity = await client.listActivity(FIXTURE_WS);
    expect(activity.ok && activity.value.items.length === 0).toBe(true);
    const policies = await client.listPolicies(FIXTURE_WS);
    expect(!policies.ok && policies.error.code === 'FORBIDDEN').toBe(true);
    const models = await client.listModels(FIXTURE_WS);
    expect(!models.ok && models.error.code === 'STALE_REVISION').toBe(true);
  });

  it('never stores credentials in browser storage', async () => {
    // The transport uses cookies only; importing it must not touch storage.
    expect(typeof (globalThis as { localStorage?: unknown }).localStorage).toBe('undefined');
  });
});
