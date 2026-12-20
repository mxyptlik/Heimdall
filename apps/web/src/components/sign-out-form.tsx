import type { ReactNode } from 'react';

/**
 * Sign out (FE035).
 *
 * A plain form POST rather than a button with an onClick: it works with JavaScript
 * disabled, which is the same reason the navigation disclosure is a `<details>`, and the
 * route it posts to is where revocation happens, so the control carries no session logic
 * of its own. `method="post"` is required — a GET would let a prefetch or a link preview
 * sign somebody out.
 */
export function SignOutForm({
  className,
  children = 'Sign out',
}: {
  className?: string;
  children?: ReactNode;
}) {
  return (
    <form action="/console/logout" method="post" className={className ?? 'm-0'}>
      <button
        type="submit"
        className="min-h-11 cursor-pointer rounded-sm border border-border bg-transparent px-3 py-2 text-[0.8125rem] text-ink hover:bg-surface-sunken"
      >
        {children}
      </button>
    </form>
  );
}
