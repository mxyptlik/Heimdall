import type { ReactNode } from 'react';
import { BrandMark } from '@/components/brand';
import { ThemeToggle } from '@/components/theme-toggle';
import { signOut } from '@/lib/workspace-actions';

/** Frame for the `/workspaces` pages. */
export function WorkspaceShell({ email, children }: { email?: string; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-[1100px] px-6 max-[800px]:px-4">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-border py-5">
        <BrandMark />
        <div className="flex flex-wrap items-center gap-4 text-sm text-muted">
          {email ? (
            <>
              <span className="[overflow-wrap:anywhere]">{email}</span>
              <form action={signOut} className="m-0">
                <button
                  type="submit"
                  className="min-h-11 cursor-pointer rounded-sm border border-border bg-transparent px-3 py-2 text-ink hover:bg-surface-sunken"
                >
                  Sign out
                </button>
              </form>
            </>
          ) : null}
          <ThemeToggle />
        </div>
      </header>
      <div className="heimdall-console-main">
        <main id="main">{children}</main>
      </div>
    </div>
  );
}
