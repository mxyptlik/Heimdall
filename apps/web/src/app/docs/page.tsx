import Link from 'next/link';
import { DocsShell } from '@/components/docs-shell';
import { DocsSearch } from '@/components/docs-search';
import { CodePanes } from '@/components/code-panes';
import { groupDocs, loadDocs, searchIndex } from '@/lib/docs';
import { loadExample } from '@/lib/examples';
import { PLACEHOLDER_SDK_DOCS_URL } from '@/lib/site-links';

export const metadata = { title: 'Documentation', alternates: { canonical: '/docs' } };

/**
 * Documentation landing.
 *
 * Composition follows the approved reference: a strong left explanation with the
 * first-success action, and a real code sample in an editor-like frame on the
 * right. What it deliberately does not do is simulate product activity — the
 * samples are the authored examples the setup guide and SDKs actually use, and the
 * status line reports a verifiable fact rather than invented agent activity.
 *
 * The entrance is a single `motion-safe:` rise. Under reduced motion, and without
 * JavaScript, every pane and the whole navigation are already present in the HTML.
 */
export default function DocsPage() {
  const docs = loadDocs();

  return (
    <DocsShell>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] items-start gap-12 pt-12 max-[901px]:grid-cols-[minmax(0,1fr)] max-[901px]:gap-8">
        <section className="motion-safe:animate-rise">
          <p className="mb-3 text-xs font-semibold uppercase tracking-[0.14em] text-accent">
            Python · TypeScript · HTTP
          </p>
          <h1 className="max-w-[18ch] font-display text-[clamp(2.6rem,4.4vw,3.9rem)] font-normal leading-[1.08]">
            Route every request with evidence.
          </h1>
          <p className="mt-5 max-w-[46ch] text-lg text-muted">
            Pick the model per request under a policy you control — quality floors, latency and
            egress limits, budget caps — and get the decision back with its reasons.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link className="heimdall-button" href="/docs/getting-started">
              Make your first request
            </Link>
            <Link className="heimdall-button heimdall-button--secondary" href="/setup">
              Integration setup
            </Link>
          </div>
          <p className="mt-6 text-xs text-muted">
            Two SDKs, one request shape. Prefer raw HTTP? The{' '}
            <a href={PLACEHOLDER_SDK_DOCS_URL}>full reference</a> covers the wire format.
          </p>
        </section>

        <section
          aria-labelledby="first-request-heading"
          className="min-w-0 motion-safe:animate-rise [animation-delay:80ms]"
        >
          <h2 id="first-request-heading" className="sr-only">
            A first request
          </h2>
          {docs.length === 0 ? (
            <p role="status">
              No documentation content was found in this build. The gateway reference is still
              served at <code>/openapi.json</code>.
            </p>
          ) : (
            <CodePanes
              samples={[
                { language: 'python', code: loadExample('python-first-request.py') },
                { language: 'python-async', code: loadExample('python-async-request.py') },
                { language: 'typescript', code: loadExample('typescript-first-request.ts') },
              ]}
              caption="Switch language with the arrow keys. Your choice is remembered."
            />
          )}
        </section>
      </div>

      {docs.length > 0 ? (
        <>
          <hr className="my-14 border-border" />

          <section aria-labelledby="browse-heading">
            <h2 id="browse-heading" className="mb-6">
              Browse the documentation
            </h2>
            <DocsSearch index={searchIndex()} />
            <div className="grid grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-8">
              {groupDocs().map((group) => (
                <section key={group.group} aria-labelledby={`g-${group.group}`}>
                  <h3
                    id={`g-${group.group}`}
                    className="mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-muted"
                  >
                    {group.group.replace(/-/g, ' ')}
                  </h3>
                  <ul className="m-0 list-none space-y-2 p-0">
                    {group.docs.map((doc) => (
                      <li key={doc.slug}>
                        <Link
                          className="text-sm no-underline hover:text-accent"
                          href={`/docs/${doc.slug}`}
                        >
                          {doc.title}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
              <section aria-labelledby="g-reference">
                <h3
                  id="g-reference"
                  className="mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-muted"
                >
                  Reference
                </h3>
                <ul className="m-0 list-none space-y-2 p-0">
                  <li>
                    <Link className="text-sm no-underline hover:text-accent" href="/docs/reference">
                      API reference
                    </Link>
                  </li>
                  <li>
                    <Link
                      className="text-sm no-underline hover:text-accent"
                      href="/docs/reference/errors"
                    >
                      Errors
                    </Link>
                  </li>
                  <li>
                    <Link className="text-sm no-underline hover:text-accent" href="/setup">
                      Integration setup
                    </Link>
                  </li>
                </ul>
              </section>
            </div>
          </section>
        </>
      ) : null}
    </DocsShell>
  );
}
