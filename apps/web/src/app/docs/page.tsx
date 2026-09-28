import Link from 'next/link';
import { DocsShell } from '@/components/docs-shell';
import { groupDocs, loadDocs } from '@/lib/docs';

export const metadata = { title: 'Documentation', alternates: { canonical: '/docs' } };

/**
 * Documentation index (FE031). Rendered from the authored Markdown under
 * `content/docs` through the tested FE014 pipeline, so the navigation always
 * reflects real files. When no content is present the page says so rather than
 * showing an invented table of contents.
 */
export default function DocsPage() {
  const docs = loadDocs();

  return (
    <DocsShell>
      <section className="heimdall-hero">
        <h1>Documentation</h1>
        <p className="heimdall-lede">
          Connect your application, set its routing policy and understand every model decision.
          Start with a guide, then use the concepts and API reference as you build.
        </p>
      </section>

      {docs.length === 0 ? (
        <div className="heimdall-notice" role="status">
          No documentation content was found in this build. Check that <code>content/docs</code> is
          present; the reference is otherwise served from the gateway at <code>/openapi.json</code>.
        </div>
      ) : (
        <>
          <div className="heimdall-docs-start">
            <h2>Your first request</h2>
            <p>Set up a workspace, connect a provider and call Heimdall from your server.</p>
            <div className="heimdall-actions">
              <Link className="heimdall-button" href="/docs/getting-started">
                Start here
              </Link>
              <Link
                className="heimdall-button heimdall-button--secondary"
                href="/docs/guides/quickstart-python"
              >
                Python
              </Link>
              <Link
                className="heimdall-button heimdall-button--secondary"
                href="/docs/guides/quickstart-typescript"
              >
                TypeScript
              </Link>
            </div>
          </div>
          <div className="heimdall-docs-groups">
            {groupDocs().map((group) => (
              <section
                key={group.group}
                className="heimdall-section"
                aria-labelledby={`g-${group.group}`}
              >
                <h2 id={`g-${group.group}`} style={{ textTransform: 'capitalize' }}>
                  {group.group.replace(/-/g, ' ')}
                </h2>
                <ul>
                  {group.docs.map((doc) => (
                    <li key={doc.slug}>
                      <Link href={`/docs/${doc.slug}`}>{doc.title}</Link>
                      <span> — {doc.description}</span>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </>
      )}

      <section className="heimdall-section" aria-labelledby="reference">
        <h2 id="reference">API reference</h2>
        <p>
          The gateway serves an OpenAPI document describing its inference operations and canonical
          schemas. Console contracts are maintained separately. Match the reference to your deployed
          gateway version; a documented operation is not evidence that a provider is enabled.
        </p>
        <p>
          <Link href="/docs/reference">Read the API reference →</Link>
        </p>
      </section>
    </DocsShell>
  );
}
