'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';

export interface SearchEntry {
  readonly slug: string;
  readonly title: string;
  readonly description: string;
  readonly headings: readonly string[];
  readonly headingLinks?: readonly { text: string; id: string }[];
  readonly text: string;
}

/**
 * Documentation search (FE031). A client-side filter over a public-only index:
 * no third-party service, no query is transmitted anywhere, and a term match is
 * shown with the heading it hit. Private docs never reach this component because
 * the index excludes them at build time.
 */
export function DocsSearch({ index }: { index: readonly SearchEntry[] }) {
  const [query, setQuery] = useState('');
  const trimmed = query.trim().toLowerCase();

  const results = useMemo(() => {
    if (trimmed.length < 2) return [];
    return index
      .map((entry) => {
        const titleHit = entry.title.toLowerCase().includes(trimmed);
        const descriptionHit = entry.description.toLowerCase().includes(trimmed);
        const headingHit = entry.headings.find((heading) =>
          heading.toLowerCase().includes(trimmed),
        );
        const textHit = entry.text.toLowerCase().includes(trimmed);
        const score =
          (titleHit ? 4 : 0) + (descriptionHit ? 3 : 0) + (headingHit ? 2 : 0) + (textHit ? 1 : 0);
        return { entry, score, headingHit };
      })
      .filter((match) => match.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 10);
  }, [index, trimmed]);

  return (
    <div className="heimdall-docs-search">
      <label htmlFor="docs-search">Search the documentation</label>
      <input
        id="docs-search"
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="e.g. policy, idempotency, cost"
        aria-describedby="docs-search-hint"
        autoComplete="off"
      />
      <p id="docs-search-hint">Type at least two characters. Nothing is sent to a server.</p>
      <div aria-live="polite">
        {trimmed.length < 2 ? null : results.length === 0 ? (
          <p role="status">
            No page matches “{query}”. Try a broader term, or browse the sections below.
          </p>
        ) : (
          <ul>
            {results.map(({ entry, headingHit }) => (
              <li key={entry.slug}>
                <Link
                  href={`/docs/${entry.slug}${entry.headingLinks?.find((heading) => heading.text === headingHit)?.id ? '#' + entry.headingLinks.find((heading) => heading.text === headingHit)!.id : ''}`}
                >
                  {entry.title}
                </Link>
                {headingHit ? <span> — matches “{headingHit}”</span> : null}
                <span> — {entry.description}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
