import type { AnchorHTMLAttributes, ReactNode } from 'react';

/**
 * Test shim for `next/link`: renders a plain anchor with the same props so shell
 * components can be tested outside the Next.js runtime.
 */
export default function Link({
  href,
  children,
  ...rest
}: { href: string; children: ReactNode } & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'>) {
  return (
    <a href={href} {...rest}>
      {children}
    </a>
  );
}
