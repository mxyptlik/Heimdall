import { notFound } from 'next/navigation';
import Link from 'next/link';
import { DocsShell } from '@/components/docs-shell';
import { MarkdownContent } from '@/components/markdown-content';
import { findDoc, loadDocs } from '@/lib/docs';
import { titleAnchorFor } from '@/lib/markdown';

/**
 * One documentation page (W10).
 *
 * The body is rendered through the W10 Markdown renderer, so fenced code becomes a
 * real copyable, syntax-coloured block and prose becomes semantic elements. The
 * slug is a catch-all because docs are authored in a nested layout
 * (`concepts/routing`), so a deep link mirrors the file path.
 *
 * Reading aids: an on-this-page outline built from the authored headings, and
 * previous/next links following the same order as the sidebar, so a reader can move
 * through the set without returning to the index.
 */
export function generateStaticParams() {
  return loadDocs().map((doc) => ({ slug: doc.slug.split('/') }));
}

export async function generateMetadata({ params }: { params: Promise<{ slug: string[] }> }) {
  const { slug } = await params;
  const doc = findDoc(slug.join('/'));
  return doc
    ? {
        title: doc.title,
        description: doc.description,
        alternates: { canonical: `/docs/${doc.slug}` },
      }
    : { title: 'Not found' };
}

export default async function DocPage({ params }: { params: Promise<{ slug: string[] }> }) {
  const { slug } = await params;
  const doc = findDoc(slug.join('/'));
  if (!doc) notFound();

  const all = loadDocs();
  const index = all.findIndex((entry) => entry.slug === doc.slug);
  const previous = index > 0 ? all[index - 1] : undefined;
  const next = index >= 0 && index < all.length - 1 ? all[index + 1] : undefined;

  return (
    <DocsShell activeSlug={doc.slug}>
      <article className="pb-16">
        <header>
          <h1 id={titleAnchorFor(doc.body, doc.title)} className="mb-3 mt-0 scroll-mt-24">
            {doc.title}
          </h1>
          <p className="mb-2 max-w-[62ch] text-lg text-muted">{doc.description}</p>
          <p className="mb-8 text-xs text-muted">
            Updated {doc.updated} · {doc.version}
            {doc.tags.length > 0 ? ` · ${doc.tags.join(', ')}` : ''}
          </p>
        </header>

        {doc.headings.length > 0 ? (
          <nav aria-label="On this page" className="mb-10 rounded-lg bg-surface-sunken p-4">
            <h2 className="mb-2 mt-0 text-xs font-semibold uppercase tracking-[0.12em] text-muted">
              On this page
            </h2>
            <ul className="m-0 list-none space-y-1 p-0">
              {doc.headings.map((heading) => (
                <li key={heading}>
                  <a className="text-sm no-underline hover:text-accent" href={`#${heading}`}>
                    {heading.replace(/-/g, ' ')}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        ) : null}

        <MarkdownContent body={doc.body} title={doc.title} />

        <nav
          aria-label="Article"
          className="mt-14 flex flex-wrap justify-between gap-4 border-t border-border pt-6"
        >
          {previous ? (
            <Link className="no-underline" href={`/docs/${previous.slug}`}>
              ← {previous.title}
            </Link>
          ) : (
            <span />
          )}
          {next ? (
            <Link className="no-underline" href={`/docs/${next.slug}`}>
              {next.title} →
            </Link>
          ) : null}
        </nav>

        <p className="mt-8">
          <Link href="/docs">← All documentation</Link>
        </p>
      </article>
    </DocsShell>
  );
}
