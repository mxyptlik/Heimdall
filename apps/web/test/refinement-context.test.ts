import { beforeEach, describe, expect, it, vi } from 'vitest';
import { costMinorLabel } from '../src/lib/cost-label';

const session = vi.hoisted(() => ({ getConsoleSession: vi.fn(), consoleApi: vi.fn() }));
vi.mock('../src/lib/console-session', () => session);
import { loadConsolePage } from '../src/lib/console-page';
import { loadRequestSetup } from '../src/lib/request-setup';

beforeEach(() => vi.resetAllMocks());
describe('workspace context under partial failure', () => {
  const context = {
    displayName: 'Reader',
    email: 'reader@example.test',
    workspaces: [
      { workspaceId: 'alpha', name: 'Alpha', role: 'owner' },
      { workspaceId: 'beta', name: 'Beta', role: 'viewer' },
    ],
    csrfToken: 'test-token',
  };
  it('retains the signed-in workspace and account when resource data is unavailable', async () => {
    session.getConsoleSession.mockResolvedValue({ context, cookieHeader: 'test-only' });
    const loader = vi.fn().mockResolvedValue({ ok: false, status: 503, message: 'Unavailable' });
    const result = await loadConsolePage('beta', loader);
    expect(result).toEqual({
      workspaces: context.workspaces,
      activeWorkspaceId: 'beta',
      accountLabel: 'Reader',
      error: { status: 503, message: 'Unavailable' },
    });
    expect(loader.mock.calls[0]?.[0].workspaceId).toBe('beta');
  });
  it('never forwards an unowned workspace from a URL', async () => {
    session.getConsoleSession.mockResolvedValue({ context, cookieHeader: 'test-only' });
    const loader = vi.fn().mockResolvedValue({ ok: true, value: [] });
    await loadConsolePage('not-owned', loader);
    expect(loader.mock.calls[0]?.[0].workspaceId).toBe('alpha');
  });
  it('keeps failed readiness unknown without discarding available policy choices', async () => {
    session.consoleApi.mockImplementation((path: string) =>
      Promise.resolve(
        path.endsWith('/readiness')
          ? { ok: false, status: 503, message: 'Unavailable' }
          : path.endsWith('/policies')
            ? { ok: true, value: { versions: [{ version: 'v1', active: true }] } }
            : { ok: true, value: { applications: [] } },
      ),
    );
    const result = await loadRequestSetup({ workspaceId: 'alpha', cookieHeader: 'test-only' });
    expect(result.value.readiness).toBeNull();
    expect(result.value.policies).toHaveLength(1);
    expect(result.value.errors).toEqual(['Readiness: Unavailable']);
  });
});

describe('exact ledger unit labels', () => {
  it('preserves fractional minor units and values beyond numeric precision', () => {
    expect(costMinorLabel('100', 'USD')).toBe('100 USD minor units');
    expect(costMinorLabel('900719925474099300.000001', 'USD')).toBe(
      '900719925474099300.000001 USD minor units',
    );
    expect(costMinorLabel(null, 'USD')).toBe('unknown');
    expect(costMinorLabel('0', null)).toBe('0 currency unspecified minor units');
  });
});
