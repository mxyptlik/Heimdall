import { notFound } from 'next/navigation';
import Link from 'next/link';
import { DocsShell } from '@/components/docs-shell';
import { findDoc, loadDocs } from '@/lib/docs';
import { parseMarkdown } from '@heimdall/docs';
import { MarkdownContent } from '@/components/markdown-content';

/**
 * One documentation page (FE031). The slug is a catch-all because docs are
 * authored in a nested layout (`concepts/routing`), so a deep link mirrors the
 * file path. A safe shared AST produces semantic content and the exact same
 * heading IDs used by navigation, link checks and search. Raw HTML stays text.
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
  const parsed = parseMarkdown(doc.body);
  const first = parsed.blocks[0];
  const titleHeading =
    first?.type === 'heading' && first.depth === 1 && first.text === doc.title ? first : null;
  const headings = parsed.headings.filter((heading) => heading.id !== titleHeading?.id);
  const docs = loadDocs();
  const position = docs.findIndex((entry) => entry.slug === doc.slug);
  const previous = docs[position - 1];
  const next = docs[position + 1];

  return (
    <DocsShell activeSlug={doc.slug}>
      <article className="heimdall-doc">
        <header>
          <h1 id={titleHeading?.id}>{doc.title}</h1>
          <p className="heimdall-lede">{doc.description}</p>
          <p className="heimdall-doc-meta">
            Updated {doc.updated} · {doc.version}
            {doc.tags.length > 0 ? ` · ${doc.tags.join(', ')}` : ''}
          </p>
        </header>

        {headings.length > 0 ? (
          <nav aria-label="On this page">
            <div className="heimdall-doc-outline-desktop">
              <h2>On this page</h2>
              <ul>
                {headings.map((heading) => (
                  <li key={heading.id}>
                    <a href={`#${heading.id}`}>{heading.text}</a>
                  </li>
                ))}
              </ul>
            </div>
            <details className="heimdall-doc-outline-mobile">
              <summary>On this page</summary>
              <ul>
                {headings.map((heading) => (
                  <li key={heading.id}>
                    <a href={`#${heading.id}`}>{heading.text}</a>
                  </li>
                ))}
              </ul>
            </details>
          </nav>
        ) : null}

        <MarkdownContent body={doc.body} title={doc.title} />
      </article>

      <nav className="heimdall-doc-pagination" aria-label="Documentation sequence">
        {previous ? (
          <Link href={`/docs/${previous.slug}`}>
            <span>Previous</span>
            {previous.title}
          </Link>
        ) : (
          <Link href="/docs">
            <span>Overview</span>All documentation
          </Link>
        )}
        {next ? (
          <Link href={`/docs/${next.slug}`}>
            <span>Next</span>
            {next.title}
          </Link>
        ) : (
          <Link href="/docs/reference">
            <span>Reference</span>Explore the API
          </Link>
        )}
      </nav>
    </DocsShell>
  );
}
