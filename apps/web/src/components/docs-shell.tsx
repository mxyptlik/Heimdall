import Link from 'next/link';
import type { ReactNode } from 'react';
import { groupDocs, searchIndex } from '@/lib/docs';
import { SiteChrome } from './site-chrome';
import { DocsSearch } from './docs-search';

/**
 * Documentation shell (Tailwind migration W07).
 *
 * Preserved deliberately:
 *
 * - the **mobile navigation is a `<details>` disclosure**, so browsing works with
 *   JavaScript disabled;
 * - the sidebar is sticky and independently scrollable on wide screens and becomes
 *   static below 900px, which is the approved reading layout;
 * - the public/private document split is unchanged: `groupDocs()` and
 *   `searchIndex()` already exclude private documents, and this shell adds no new
 *   source of navigation.
 */
export function DocsShell({ children, activeSlug }: { children: ReactNode; activeSlug?: string }) {
  return (
    <SiteChrome surface="docs">
      <div className="grid grid-cols-[224px_minmax(0,1fr)] gap-12 pt-8 max-[901px]:grid-cols-[minmax(0,1fr)] max-[901px]:gap-6">
        <aside
          className="sticky top-6 max-h-[calc(100dvh-48px)] self-start overflow-y-auto border-r border-border pb-6 pr-6 max-[901px]:static max-[901px]:max-h-none max-[901px]:border-0 max-[901px]:p-0"
          aria-label="Documentation navigation"
        >
          <details className="hidden max-[901px]:block max-[901px]:border-b max-[901px]:border-border max-[901px]:pb-4">
            <summary className="min-h-11 cursor-pointer">Browse documentation</summary>
            <div className="py-4">
              <DocNav activeSlug={activeSlug} />
            </div>
          </details>
          <div className="max-[901px]:hidden">
            <DocNav activeSlug={activeSlug} />
          </div>
        </aside>
        <div className="min-w-0">
          <DocsSearch index={searchIndex()} />
          {children}
        </div>
      </div>
    </SiteChrome>
  );
}

/** Shared link treatment for both the desktop sidebar and the mobile disclosure. */
const NAV_LINK =
  'block rounded-sm px-3 py-2 text-[0.8125rem] text-muted no-underline hover:bg-surface-sunken';

function DocNav({ activeSlug }: { activeSlug?: string }) {
  return (
    <nav aria-label="Documentation">
      <Link
        className={`${NAV_LINK} ${activeSlug === undefined ? 'bg-surface-sunken text-accent' : ''}`}
        href="/docs"
        aria-current={activeSlug === undefined ? 'page' : undefined}
      >
        Documentation
      </Link>
      {groupDocs().map(({ group, docs }) => (
        <section key={group}>
          <h2 className="mx-3 mb-2 mt-6 font-sans text-[0.8125rem] font-semibold capitalize">
            {group.replace(/-/g, ' ')}
          </h2>
          <ul className="m-0 list-none p-0">
            {docs.map((doc) => (
              <li key={doc.slug}>
                <Link
                  className={`${NAV_LINK} ${activeSlug === doc.slug ? 'bg-surface-sunken text-accent' : ''}`}
                  href={`/docs/${doc.slug}`}
                  aria-current={activeSlug === doc.slug ? 'page' : undefined}
                >
                  {doc.title}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <Link
        className={`${NAV_LINK} ${activeSlug === 'reference' ? 'bg-surface-sunken text-accent' : ''}`}
        href="/docs/reference"
        aria-current={activeSlug === 'reference' ? 'page' : undefined}
      >
        API reference
      </Link>
    </nav>
  );
}
