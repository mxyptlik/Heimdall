import Link from 'next/link';
import type { ReactNode } from 'react';
import { BrandMark } from './brand';
import { NavigationLink } from './navigation-link';
import { ThemeToggle } from './theme-toggle';
import { SessionLinks } from './session-links';
import { APP_VERSION } from '@/lib/site-links';

interface NavItem {
  readonly href: string;
  readonly label: string;
}

const PRIMARY_NAV: readonly NavItem[] = [
  { href: '/product', label: 'Product' },
  { href: '/models', label: 'Models' },
  { href: '/docs', label: 'Docs' },
  { href: '/setup', label: 'Set up' },
  { href: '/self-host', label: 'Self-host' },
];

const FOOTER_NAV: readonly NavItem[] = [
  { href: '/docs', label: 'Documentation' },
  { href: '/trust', label: 'Trust' },
  { href: '/support', label: 'Support' },
  { href: '/status', label: 'Status' },
  { href: '/changelog', label: 'Changelog' },
  { href: '/legal/privacy', label: 'Privacy' },
  { href: '/legal/terms', label: 'Terms' },
];

/**
 * The shared page gutter. Written once because every shell was repeating it.
 *
 * `w-[min(100%,1200px)]` and the `px-5 sm:px-8` step reproduce the approved
 * composition exactly; the narrow gutter is 20px, which is not a Tailwind default
 * spacing stop, so it is expressed rather than approximated.
 */
const SHELL = 'mx-auto w-[min(100%,1200px)] px-5 sm:px-8';

/**
 * Public shell (FE028; Tailwind migration W07).
 *
 * The chrome is now Tailwind. What is deliberately preserved:
 *
 * - the **no-JS menu**: `<details>`/`<summary>` means navigation works with
 *   JavaScript disabled, which a state-driven disclosure would not;
 * - the two real breakpoints (960px and 640px) via the `nav`/`narrow` variants
 *   declared in the theme, rather than Tailwind's default stops, so the layout
 *   changes at the widths the approved design uses;
 * - the docs surface's wider measure and its gutters. These used to arrive from a
 *   `heimdall-surface-*` compatibility class on `<main>` whose name was built by string
 *   interpolation, which made it invisible to any search for the class. That class is
 *   gone: the surface now carries its own utilities, so nothing that styles this shell
 *   is unreachable by name.
 */
/**
 * Per-surface styling for `<main>`.
 *
 * Only the docs surface needs anything: it takes a wider measure than the prose
 * surfaces and its own gutters. The breakpoint is written `max-[641px]:` because
 * Tailwind's `max-*` variants are exclusive — `max-[641px]:` compiles to
 * `width < 641`, i.e. `width <= 640`, which is exactly the retired
 * `@media (max-width: 640px)`.
 */
const SURFACE: Record<'public' | 'docs' | 'auth', string> = {
  public: '',
  docs: 'max-w-[1600px] px-8 max-[641px]:px-5',
  auth: '',
};

export function SiteChrome({
  children,
  surface = 'public',
}: {
  children: ReactNode;
  surface?: 'public' | 'docs' | 'auth';
}) {
  return (
    <>
      <a
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-sm focus:border focus:border-border focus:bg-surface focus:px-3 focus:py-2"
        href="#main"
      >
        Skip to content
      </a>
      <header
        className={`${SHELL} flex min-h-24 items-center justify-between gap-4 border-b border-border max-nav:grid max-nav:grid-cols-[1fr_auto] max-nav:py-5 max-narrow:gap-x-3 max-narrow:gap-y-3.5`}
      >
        <BrandMark />
        <nav aria-label="Primary" className="min-w-0 max-narrow:col-start-2 max-narrow:row-start-1">
          <details className="hidden max-narrow:block">
            <summary className="cursor-pointer rounded-sm border border-border px-3.5 py-2.5 text-sm">
              Menu
            </summary>
            <ul className="mt-3 flex list-none flex-col p-0">
              {PRIMARY_NAV.map((item) => (
                <li key={item.href}>
                  <NavigationLink href={item.href} className="block py-2.5">
                    {item.label}
                  </NavigationLink>
                </li>
              ))}
            </ul>
          </details>
          <ul className="m-0 flex list-none gap-6 p-0 max-nav:gap-4 max-narrow:hidden">
            {PRIMARY_NAV.map((item) => (
              <li key={item.href}>
                <NavigationLink href={item.href}>{item.label}</NavigationLink>
              </li>
            ))}
          </ul>
        </nav>
        <div className="flex shrink-0 items-center gap-4 max-narrow:col-span-2 max-narrow:row-start-2 max-narrow:flex-wrap max-narrow:justify-start max-narrow:gap-x-4 max-narrow:gap-y-2">
          <ThemeToggle />
          <SessionLinks />
        </div>
      </header>
      <main id="main" className={`${SHELL} ${SURFACE[surface]}`.trim()}>
        {children}
      </main>
      <footer className="mt-16 border-t border-border bg-surface-sunken py-10 text-sm text-muted">
        <div className={`${SHELL} grid gap-8`}>
          <nav aria-label="Footer">
            <ul className="m-0 flex list-none flex-wrap gap-x-7 gap-y-4 p-0">
              {FOOTER_NAV.map((item) => (
                <li key={item.href}>
                  <Link href={item.href}>{item.label}</Link>
                </li>
              ))}
            </ul>
          </nav>
          <p>
            Heimdall routes coding-agent, chat and RAG requests under your policy. Tools are
            selected, never executed.{' '}
            <span aria-label={`version ${APP_VERSION}`}>{APP_VERSION}</span>
          </p>
        </div>
      </footer>
    </>
  );
}
