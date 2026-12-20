'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import type { ReactNode } from 'react';

const items = [
  ['/console', 'Overview'],
  ['/console/applications', 'Applications'],
  ['/console/keys', 'API keys'],
  ['/console/connections', 'Connections'],
  ['/console/models', 'Models'],
  ['/console/policies', 'Policies'],
  ['/console/tools', 'Tools'],
  ['/console/routes', 'Route preview'],
  ['/console/playground', 'Playground'],
  ['/console/requests', 'Activity'],
  ['/console/usage', 'Usage'],
  ['/console/billing', 'Billing'],
  ['/console/team', 'Team'],
  ['/console/support', 'Support'],
  ['/console/settings', 'Settings'],
] as const;

const platformItems = [
  ['/admin', 'Overview'],
  ['/admin/registration', 'Registration'],
  ['/admin/flags', 'Feature flags'],
  ['/admin/budget', 'Test budget'],
  ['/admin/support', 'Support inbox'],
] as const;

/**
 * Presentation context only; the gateway authorizes every resource and mutation.
 *
 * Tailwind migration W07. The desktop navigation and the narrow-screen
 * `<details>` disclosure share one `navigation` element so the active-route logic
 * and the module boundaries cannot drift between two copies. The disclosure keeps
 * the console navigable with JavaScript disabled.
 */
export function ConsoleNavigation({
  workspaceId,
  surface = 'console',
  account,
}: {
  workspaceId: string | null;
  surface?: 'console' | 'platform';
  account?: ReactNode;
}) {
  const pathname = usePathname();
  const choices = surface === 'console' ? items : platformItems;
  const current =
    choices.find(
      ([path]) =>
        path === pathname ||
        (path !== '/console' && path !== '/admin' && pathname.startsWith(`${path}/`)),
    )?.[1] ?? 'Overview';
  const groups =
    surface === 'console'
      ? [
          { label: 'Workspace', paths: ['/console'] },
          {
            label: 'Configure',
            paths: ['/console/applications', '/console/keys', '/console/connections'],
          },
          {
            label: 'Routing',
            paths: ['/console/models', '/console/policies', '/console/tools', '/console/routes'],
          },
          {
            label: 'Run and inspect',
            paths: ['/console/playground', '/console/requests', '/console/usage'],
          },
          {
            label: 'Manage',
            paths: ['/console/billing', '/console/team', '/console/support', '/console/settings'],
          },
        ]
      : [{ label: 'Platform', paths: platformItems.map(([path]) => path) }];
  const navigation = (
    <nav aria-label={surface === 'console' ? 'Console' : 'Platform'}>
      {groups.map((group) => (
        <section key={group.label} aria-label={group.label}>
          <h2 className="mx-3 mb-2 mt-6 font-sans text-[0.8125rem] font-semibold text-muted">
            {group.label}
          </h2>
          <ul className="m-0 list-none p-0">
            {choices
              .filter(([path]) => group.paths.includes(path))
              .map(([path, label]) => {
                const active =
                  path === '/console' || path === '/admin'
                    ? pathname === path
                    : pathname === path || pathname.startsWith(`${path}/`);
                return (
                  <li key={path} className="not-first:mt-1">
                    <Link
                      className={
                        'block min-h-10 rounded-sm px-3 py-2.5 text-sm font-medium no-underline ' +
                        (active
                          ? 'bg-surface-raised font-semibold text-accent'
                          : 'text-muted hover:bg-surface hover:text-ink')
                      }
                      href={
                        workspaceId ? `${path}?workspace=${encodeURIComponent(workspaceId)}` : path
                      }
                      aria-current={active ? 'page' : undefined}
                    >
                      {label}
                    </Link>
                  </li>
                );
              })}
          </ul>
        </section>
      ))}
    </nav>
  );
  return (
    <>
      {/*
       * The account block is rendered in BOTH branches, and that is the fix rather than a
       * detail: it used to live only inside the `<details>` below, which is `hidden` above
       * 800px — so on a desktop the console had no sign-out anywhere. A sign-out that only
       * exists in the collapsed mobile menu is not a sign-out.
       *
       * The wide branch grows to fill the sidebar so `mt-auto` on the account pins it to
       * the bottom of the viewport rather than leaving it below however many navigation
       * items there happen to be. The narrow branch keeps it inside the disclosure, which
       * is where a mobile menu belongs.
       */}
      <div className="flex min-h-0 flex-1 flex-col max-[800px]:hidden">
        {navigation}
        {account}
      </div>
      <details className="hidden min-w-0 max-[800px]:block">
        <summary className="min-h-11 cursor-pointer py-3 font-semibold">
          {current} — {surface === 'console' ? 'Workspace menu' : 'Platform menu'}
        </summary>
        {navigation}
        {account}
      </details>
    </>
  );
}
