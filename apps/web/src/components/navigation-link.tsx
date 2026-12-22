'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import type { ReactNode } from 'react';

/**
 * A navigation link that marks the current page.
 *
 * `className` is optional and defaults to nothing, so the desktop navigation and
 * the mobile disclosure can style the same link differently without forking the
 * active-route logic.
 */
export function NavigationLink({
  href,
  children,
  className,
}: {
  href: string;
  children: ReactNode;
  className?: string;
}) {
  const pathname = usePathname() ?? '';
  return (
    <Link
      href={href}
      className={className}
      aria-current={pathname === href || pathname.startsWith(`${href}/`) ? 'page' : undefined}
    >
      {children}
    </Link>
  );
}
