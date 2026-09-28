import Link from 'next/link';
import type { ReactNode } from 'react';
import { groupDocs, searchIndex } from '@/lib/docs';
import { SiteChrome } from './site-chrome';
import { DocsSearch } from './docs-search';

export function DocsShell({ children, activeSlug }: { children: ReactNode; activeSlug?: string }) {
  return (
    <SiteChrome surface="docs">
      <div className="heimdall-docs-layout">
        <aside className="heimdall-docs-sidebar" aria-label="Documentation navigation">
          <details className="heimdall-docs-mobile-nav">
            <summary>Browse documentation</summary>
            <DocNav activeSlug={activeSlug} />
          </details>
          <div className="heimdall-docs-desktop-nav">
            <DocNav activeSlug={activeSlug} />
          </div>
        </aside>
        <div className="heimdall-docs-main">
          <DocsSearch index={searchIndex()} />
          {children}
        </div>
      </div>
    </SiteChrome>
  );
}

function DocNav({ activeSlug }: { activeSlug?: string }) {
  return (
    <nav aria-label="Documentation">
      <Link
        className="heimdall-docs-home"
        href="/docs"
        aria-current={activeSlug === undefined ? 'page' : undefined}
      >
        Documentation
      </Link>
      {groupDocs().map(({ group, docs }) => (
        <section key={group}>
          <h2>{group.replace(/-/g, ' ')}</h2>
          <ul>
            {docs.map((doc) => (
              <li key={doc.slug}>
                <Link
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
      <Link href="/docs/reference" aria-current={activeSlug === 'reference' ? 'page' : undefined}>
        API reference
      </Link>
    </nav>
  );
}
