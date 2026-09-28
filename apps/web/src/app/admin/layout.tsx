import type { ReactNode } from 'react';
import { requireOperator } from '@/lib/operator-session';
import { ConsoleNavigation } from '@/components/console-navigation';
import { BrandMark } from '@/components/brand';
import { ThemeToggle } from '@/components/theme-toggle';

export const metadata = { title: 'Platform operations', robots: { index: false, follow: false } };

/**
 * Platform operations shell (FE072). A separate permission domain from the
 * customer console: `requireOperator` verifies authority with the gateway and
 * redirects a non-operator, so the pages are protected server-side rather than by
 * hiding links. Marked `noindex`.
 */
export default async function AdminLayout({ children }: { children: ReactNode }) {
  const session = await requireOperator();
  const account = (
    <div className="heimdall-console-account">
      <span>{session.email}</span>
      <span className="heimdall-console-role">platform administrator</span>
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
      <aside className="heimdall-console-sidebar" aria-label="Platform navigation">
        <BrandMark />
        <p className="heimdall-console-label heimdall-console-desktop-label">Platform operations</p>
        <ConsoleNavigation workspaceId={null} surface="platform" account={account} />
        <div className="heimdall-console-desktop-account">{account}</div>
      </aside>
      <div className="heimdall-console-main">
        <header className="heimdall-console-context">
          <strong>Platform operations</strong>
          <ThemeToggle />
        </header>
        <main id="main">{children}</main>
      </div>
    </div>
  );
}
