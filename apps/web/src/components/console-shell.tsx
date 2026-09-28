import Link from 'next/link';
import type { ReactNode } from 'react';
import { BrandMark } from '@/components/brand';
import { ThemeToggle } from '@/components/theme-toggle';
import { ConsoleNavigation } from '@/components/console-navigation';
import { ConsoleRecovery } from '@/components/console-recovery';

export interface WorkspaceSummary {
  readonly workspaceId: string;
  readonly name: string;
  readonly role: string;
}

/**
 * Console shell (FE035). Navigation is rendered from the server-resolved
 * session; the server enforces authorization on every request, so a hidden link
 * is convenience, never the control. A missing workspace renders an explicit
 * empty state instead of a broken dashboard.
 */
export function ConsoleShell({
  workspaces,
  activeWorkspaceId,
  accountLabel,
  children,
  recovery = false,
}: {
  workspaces: readonly WorkspaceSummary[];
  activeWorkspaceId: string | null;
  accountLabel: string;
  children: ReactNode;
  recovery?: boolean;
}) {
  const account = (
    <div className="heimdall-console-account">
      <span>{accountLabel}</span>
      <form action="/console/logout" method="post">
        <button type="submit">Sign out</button>
      </form>
    </div>
  );
  return (
    <div className="heimdall-console">
      <a className="heimdall-sr-only" href="#main">
        Skip to content
      </a>
      <aside className="heimdall-console-sidebar" aria-label="Console navigation">
        <BrandMark />
        <ConsoleNavigation workspaceId={activeWorkspaceId} account={account} />
        <div className="heimdall-console-desktop-account">{account}</div>
      </aside>
      <div className="heimdall-console-main">
        <header className="heimdall-console-context">
          <div>
            <span className="heimdall-console-label">Workspace</span>
            {workspaces.length === 0 ? (
              <>
                <strong>No workspace yet</strong> <Link href="/console">Create a workspace</Link>
              </>
            ) : (
              <ul aria-label="Workspaces">
                {workspaces.map((workspace) => (
                  <li key={workspace.workspaceId}>
                    <Link
                      href={`/console?workspace=${encodeURIComponent(workspace.workspaceId)}`}
                      aria-current={
                        workspace.workspaceId === activeWorkspaceId ? 'page' : undefined
                      }
                    >
                      {workspace.name}
                    </Link>{' '}
                    <span className="heimdall-console-role">{workspace.role}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <ThemeToggle />
        </header>
        <main id="main">
          {children}
          {recovery ? <ConsoleRecovery workspaceId={activeWorkspaceId} /> : null}
        </main>
      </div>
    </div>
  );
}
