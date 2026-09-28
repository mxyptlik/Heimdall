import Link from 'next/link';
import type { ReactNode } from 'react';
import { BrandMark } from './brand';
import { ThemeToggle } from './theme-toggle';
import { NavigationLink } from './navigation-link';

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

const APP_VERSION = 'v0.0.0 pre-release';

/**
 * Public shell (FE028): accessible landmark navigation, a no-JS responsive menu
 * (`<details>` keeps focus on its summary), a footer with real destinations, and
 * a theme control. No private data is rendered into static HTML.
 */
export function SiteChrome({
  children,
  surface = 'public',
}: {
  children: ReactNode;
  surface?: 'public' | 'docs' | 'auth';
}) {
  return (
    <>
      <a className="heimdall-sr-only" href="#main">
        Skip to content
      </a>
      <header className="heimdall-header heimdall-shell">
        <BrandMark />
        <nav aria-label="Primary" className="heimdall-nav">
          <details className="heimdall-nav-menu">
            <summary>Menu</summary>
            <ul>
              {PRIMARY_NAV.map((item) => (
                <li key={item.href}>
                  <NavigationLink href={item.href}>{item.label}</NavigationLink>
                </li>
              ))}
            </ul>
          </details>
          <ul className="heimdall-nav-desktop">
            {PRIMARY_NAV.map((item) => (
              <li key={item.href}>
                <NavigationLink href={item.href}>{item.label}</NavigationLink>
              </li>
            ))}
          </ul>
        </nav>
        <div className="heimdall-nav-actions">
          <ThemeToggle />
          <Link className="heimdall-nav-signin" href="/signin">
            Sign in
          </Link>
          <Link className="heimdall-button" href="/signup">
            Start building
          </Link>
        </div>
      </header>
      <main id="main" className={`heimdall-shell heimdall-surface-${surface}`}>
        {children}
      </main>
      <footer className="heimdall-footer">
        <div className="heimdall-shell heimdall-footer-inner">
          <nav aria-label="Footer">
            <ul>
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
