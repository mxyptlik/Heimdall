import Link from 'next/link';
import type { ReactNode } from 'react';
import { BrandMark } from '@/components/brand';
import { ThemeToggle } from '@/components/theme-toggle';
import type { Workspace } from '@/lib/workspace-api';
import { AccountMenu } from './account-menu';
import { Toaster } from './toast';

const PAGES = [
  { path: '', name: 'Overview' },
  { path: '/keys', name: 'API keys' },
  { path: '/connections', name: 'Connections' },
  { path: '/models', name: 'Models' },
  { path: '/people', name: 'People' },
  { path: '/logs', name: 'Requests' },
  { path: '/usage', name: 'Usage' },
  { path: '/connect', name: 'Connect' },
  { path: '/settings', name: 'Settings' },
] as const;
export type PagePath = (typeof PAGES)[number]['path'];

/** Frame for the `/workspaces` pages, with links between the pages of one workspace. */
export function Shell({
  email,
  workspace,
  page,
  children,
}: {
  email?: string | undefined;
  workspace?: Workspace;
  page?: PagePath;
  children: ReactNode;
}) {
  const home = workspace ? `/workspaces/${encodeURIComponent(workspace.id)}` : '';
  return (
    <Toaster>
      <div className="hd-app mx-auto max-w-[1040px] px-6 pb-20 max-[640px]:px-4">
        <header className="flex flex-wrap items-center justify-between gap-4 py-5">
          <BrandMark />
          <div className="flex items-center gap-3">
            <ThemeToggle />
            {email ? <AccountMenu email={email} /> : null}
          </div>
        </header>
        {workspace ? (
          <>
            <p className="pb-1 font-semibold">{workspace.name}</p>
            <nav className="hd-nav" aria-label="Workspace">
              {PAGES.filter(({ path }) => path !== '/keys' || workspace.role !== 'viewer').map(
                ({ path, name }) => (
                  <Link
                    key={path}
                    href={`${home}${path}`}
                    {...(path === page ? { 'aria-current': 'page' as const } : {})}
                  >
                    {name}
                  </Link>
                ),
              )}
            </nav>
          </>
        ) : null}
        <main id="main" tabIndex={-1} className="grid gap-8 pt-8 outline-none">
          {workspace && workspace.status !== 'active' ? (
            <p role="alert" className="hd-notice">
              This workspace is suspended, so its keys do not work. Ask the person who runs this
              server.
            </p>
          ) : null}
          {children}
        </main>
      </div>
    </Toaster>
  );
}

/** A page's title, one line on what it is for, its main button, and help that opens on request. */
export function PageHead({
  title,
  children,
  action,
  help,
}: {
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  help?: readonly string[];
}) {
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="grid min-w-0 gap-2">
          <h1>{title}</h1>
          {children ? <p className="hd-lede">{children}</p> : null}
        </div>
        {action}
      </div>
      {help ? (
        <details className="hd-more justify-self-start">
          <summary>How this page works</summary>
          <ul className="m-0 list-disc pl-5">
            {help.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
