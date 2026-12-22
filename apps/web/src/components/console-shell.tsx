import Link from 'next/link';
import type { ReactNode } from 'react';
import { BrandMark } from '@/components/brand';
import { ThemeToggle } from '@/components/theme-toggle';
import { ConsoleNavigation } from '@/components/console-navigation';
import { ConsoleRecovery } from '@/components/console-recovery';
import { SignOutForm } from '@/components/sign-out-form';

export interface WorkspaceSummary {
  readonly workspaceId: string;
  readonly name: string;
  readonly role: string;
}

/**
 * Console shell (FE035; Tailwind migration W07).
 *
 * Navigation is rendered from the server-resolved session; the server enforces
 * authorization on every request, so a hidden link is convenience, never the
 * control. A missing workspace renders an explicit empty state instead of a
 * broken dashboard.
 *
 * `heimdall-console-main` is intentionally **kept** on the main wrapper: it is the
 * compatibility layer for the content typography (`h1`/`dl`/`p` sizing and the card
 * padding) that belongs to W15, and removing it now would strip those rules before
 * their replacements exist. The shell's own grid, sidebar and context bar are
 * migrated, at the approved 1100px and 800px breakpoints.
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
    <div className="mt-auto grid gap-2 border-t border-border px-3 pt-5 text-[0.8125rem] text-muted [overflow-wrap:anywhere]">
      <span>{accountLabel}</span>
      <SignOutForm />
    </div>
  );
  return (
    <div className="grid grid-cols-[232px_minmax(0,1fr)] min-h-screen max-[1100px]:grid-cols-[208px_minmax(0,1fr)] max-[800px]:grid-cols-[minmax(0,1fr)] max-[800px]:grid-rows-[auto_minmax(0,1fr)]">
      <a
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-sm focus:border focus:border-border focus:bg-surface focus:px-3 focus:py-2"
        href="#main"
      >
        Skip to content
      </a>
      <aside
        className="sticky top-0 flex h-dvh flex-col gap-8 overflow-y-auto border-r border-border bg-surface-sunken px-4 pb-5 pt-7 max-[800px]:static max-[800px]:h-auto max-[800px]:overflow-visible"
        aria-label="Console navigation"
      >
        <div className="px-3">
          <BrandMark />
        </div>
        <ConsoleNavigation workspaceId={activeWorkspaceId} account={account} />
      </aside>
      <div className="heimdall-console-main">
        <header className="mb-10 flex items-start justify-between gap-6 border-b border-border pb-6">
          <div>
            <span className="block text-[0.8125rem] text-muted">Workspace</span>
            {workspaces.length === 0 ? (
              <>
                <strong>No workspace yet</strong> <Link href="/console">Create a workspace</Link>
              </>
            ) : (
              <ul
                aria-label="Workspaces"
                className="m-0 mt-2 flex list-none flex-wrap gap-x-6 gap-y-2 p-0"
              >
                {workspaces.map((workspace) => (
                  <li key={workspace.workspaceId}>
                    <Link
                      className="text-sm text-muted no-underline aria-[current=page]:font-[650] aria-[current=page]:text-accent"
                      href={`/console?workspace=${encodeURIComponent(workspace.workspaceId)}`}
                      aria-current={
                        workspace.workspaceId === activeWorkspaceId ? 'page' : undefined
                      }
                    >
                      {workspace.name}
                    </Link>{' '}
                    <span className="text-xs text-muted">{workspace.role}</span>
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
