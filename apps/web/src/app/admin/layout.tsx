import type { ReactNode } from 'react';
import { requireOperator } from '@/lib/operator-session';
import { ConsoleNavigation } from '@/components/console-navigation';
import { BrandMark } from '@/components/brand';
import { ThemeToggle } from '@/components/theme-toggle';
import { SignOutForm } from '@/components/sign-out-form';

export const metadata = { title: 'Platform operations', robots: { index: false, follow: false } };

/**
 * Platform operations shell (FE072; Tailwind migration W07).
 *
 * A separate permission domain from the customer console: `requireOperator`
 * verifies authority with the gateway and redirects a non-operator, so the pages
 * are protected server-side rather than by hiding links. Marked `noindex`.
 *
 * `heimdall-console-main` is kept as the content-typography compatibility layer,
 * exactly as in `ConsoleShell`, until W15 migrates those page families.
 */
export default async function AdminLayout({ children }: { children: ReactNode }) {
  const session = await requireOperator();
  const account = (
    <div className="mt-auto grid gap-2 border-t border-border px-3 pt-5 text-[0.8125rem] text-muted [overflow-wrap:anywhere]">
      <span>{session.email}</span>
      <span className="text-xs text-muted">platform administrator</span>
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
        aria-label="Platform navigation"
      >
        <div className="px-3">
          <BrandMark />
        </div>
        <p className="block px-3 text-[0.8125rem] text-muted max-[800px]:hidden">
          Platform operations
        </p>
        <ConsoleNavigation workspaceId={null} surface="platform" account={account} />
        <div className="mt-auto hidden max-[800px]:block">{account}</div>
      </aside>
      <div className="heimdall-console-main">
        <header className="mb-10 flex items-start justify-between gap-6 border-b border-border pb-6">
          <strong>Platform operations</strong>
          <ThemeToggle />
        </header>
        <main id="main">{children}</main>
      </div>
    </div>
  );
}
