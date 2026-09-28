import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import { ConsoleShell } from '../src/components/console-shell';

vi.mock('next/navigation', () => ({ usePathname: () => '/console/keys' }));

afterEach(cleanup);

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    })),
  });
});

describe('console shell', () => {
  const workspaces = [
    { workspaceId: 'ws_1', name: 'Alpha', role: 'owner' },
    { workspaceId: 'ws_2', name: 'Beta', role: 'viewer' },
  ];

  it('renders labelled console navigation and marks the active workspace', () => {
    render(
      <ConsoleShell
        workspaces={workspaces}
        activeWorkspaceId="ws_1"
        accountLabel="dev@example.test"
      >
        <p>content</p>
      </ConsoleShell>,
    );
    const nav = screen.getAllByRole('navigation', { name: 'Console' })[0]!;
    for (const label of ['Overview', 'Applications', 'API keys', 'Models', 'Policies', 'Usage']) {
      expect(within(nav).getByRole('link', { name: label })).not.toBeNull();
    }
    const active = screen.getByRole('link', { name: 'Alpha' });
    expect(active.getAttribute('aria-current')).toBe('page');
    expect(screen.getByRole('link', { name: 'Beta' }).getAttribute('aria-current')).toBeNull();
    expect(screen.getByRole('main')).not.toBeNull();
    const keys = within(nav).getByRole('link', { name: 'API keys' });
    expect(keys.getAttribute('href')).toBe('/console/keys?workspace=ws_1');
    expect(keys.getAttribute('aria-current')).toBe('page');
    expect(
      within(nav).getByRole('link', { name: 'Overview' }).getAttribute('aria-current'),
    ).toBeNull();
  });

  it('shows an explicit empty state when there is no workspace', () => {
    render(
      <ConsoleShell workspaces={[]} activeWorkspaceId={null} accountLabel="dev@example.test">
        <p>content</p>
      </ConsoleShell>,
    );
    expect(screen.getByText('No workspace yet')).not.toBeNull();
    expect(screen.queryByRole('list', { name: 'Workspaces' })).toBeNull();
  });

  it('offers sign-out as a POST form, never a GET link', () => {
    const { container } = render(
      <ConsoleShell
        workspaces={workspaces}
        activeWorkspaceId="ws_1"
        accountLabel="dev@example.test"
      >
        <p>content</p>
      </ConsoleShell>,
    );
    const form = container.querySelector('form[action="/console/logout"]');
    expect(form?.getAttribute('method')).toBe('post');
    const activeLinks = Array.from(container.querySelectorAll('a')).map((a) =>
      a.getAttribute('href'),
    );
    expect(activeLinks).not.toContain('/console/logout');
  });
});
