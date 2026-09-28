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

/** Presentation context only; the gateway authorizes every resource and mutation. */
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
        <section className="heimdall-navigation-group" key={group.label} aria-label={group.label}>
          <h2>{group.label}</h2>
          <ul>
            {choices
              .filter(([path]) => group.paths.includes(path))
              .map(([path, label]) => {
                const active =
                  path === '/console' || path === '/admin'
                    ? pathname === path
                    : pathname === path || pathname.startsWith(`${path}/`);
                return (
                  <li key={path}>
                    <Link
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
      <div className="heimdall-console-desktop-navigation">{navigation}</div>
      <details className="heimdall-console-navigation">
        <summary>
          {current} · {surface === 'console' ? 'Workspace menu' : 'Platform menu'}
        </summary>
        {navigation}
        {account}
      </details>
    </>
  );
}
