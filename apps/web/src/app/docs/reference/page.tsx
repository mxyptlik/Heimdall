import Link from 'next/link';
import { DocsShell } from '@/components/docs-shell';
import { loadDocs } from '@/lib/docs';

export const metadata = { title: 'API reference', alternates: { canonical: '/docs/reference' } };

/**
 * API reference entry (FE032). The machine-readable source of truth is the
 * gateway's OpenAPI document and canonical contracts. The operation list is
 * maintained alongside routes; documentation must be checked against the runtime.
 * This page points at it and lists the authored concept and reference pages that
 * explain the semantics a schema cannot.
 */
const CONCEPTS: readonly { slug: string; title: string; blurb: string }[] = [
  {
    slug: 'concepts/routing',
    title: 'Routing',
    blurb: 'Meet hard requirements, then rank eligible candidates by expected total cost.',
  },
  {
    slug: 'concepts/policies',
    title: 'Policies',
    blurb: 'Floors and ceilings, and the rule that a workspace policy can only narrow.',
  },
  {
    slug: 'concepts/activity-and-cost',
    title: 'Activity and cost',
    blurb: 'Task context versus request identity, and what cost certainty means.',
  },
  {
    slug: 'concepts/idempotency-and-streaming',
    title: 'Idempotency and streaming',
    blurb: 'Retry safety, prepared-route claims, SSE versus aggregated JSON.',
  },
  {
    slug: 'concepts/mock-billing',
    title: 'Mock billing isolation',
    blurb: 'Why the demonstration ledger cannot touch real spend.',
  },
  {
    slug: 'reference/errors',
    title: 'Errors',
    blurb: 'Every error code with its recovery step and request-id guidance.',
  },
];

export default function ApiReferencePage() {
  const existing = new Set(loadDocs().map((doc) => doc.slug));
  const links = CONCEPTS.filter((entry) => existing.has(entry.slug));

  return (
    <DocsShell activeSlug="reference">
      <section className="heimdall-hero">
        <h1>API reference</h1>
        <p className="heimdall-lede">
          Heimdall exposes a native API, and a compatibility endpoint that speaks the OpenAI
          chat-completions shape for clients with custom-provider support. Choose the native API
          when you need routing reasons, selected tool IDs and caller-carried routing state.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="machine">
        <h2 id="machine">Machine-readable specification</h2>
        <p>
          The gateway serves its own OpenAPI document at <code>/openapi.json</code> (also{' '}
          <code>/v1/openapi.json</code>). It describes the supported inference operations using
          canonical schemas. Console contracts are maintained separately. Check the deployed gateway
          version when integrating; a specification is not proof that a provider or feature is
          enabled in your environment.
        </p>
        <ul>
          <li>
            <strong>Authentication.</strong> A scoped API key as a bearer token on the native API; a
            browser session for the console. Operator routes are a separate permission domain.
          </li>
          <li>
            <strong>Idempotency.</strong> For invocations, retain the same{' '}
            <code>Idempotency-Key</code>
            and payload when recovering the same request. A changed payload with that key is a
            conflict.
          </li>
          <li>
            <strong>Pagination.</strong> Activity supports a cursor and returns a next cursor when
            more exists. Follow the specific list operation; not every endpoint uses pagination.
          </li>
          <li>
            <strong>Errors.</strong> One envelope shape with a stable code, a message, a{' '}
            <code>retryable</code> flag and a <code>requestId</code>.
          </li>
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="native-vs-compat">
        <h2 id="native-vs-compat">Native versus compatibility</h2>
        <table>
          <caption>What each endpoint family returns</caption>
          <thead>
            <tr>
              <th scope="col">Aspect</th>
              <th scope="col">Native</th>
              <th scope="col">Compatibility</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Shape</td>
              <td>Route decisions, or invocation status and native events</td>
              <td>OpenAI chat-completions shape</td>
            </tr>
            <tr>
              <td>Decision visibility</td>
              <td>Route results include candidate, reasons and routing state</td>
              <td>Not exposed</td>
            </tr>
            <tr>
              <td>Tool selection</td>
              <td>Selected IDs in route results; definitions from tool selection</td>
              <td>Within the implemented compatibility subset</td>
            </tr>
            <tr>
              <td>Policy and retention</td>
              <td>Heimdall&apos;s, stated per request</td>
              <td>Heimdall&apos;s; not the upstream provider&apos;s</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section className="heimdall-section" aria-labelledby="concepts">
        <h2 id="concepts">Concepts and reference</h2>
        <ul>
          {links.map((entry) => (
            <li key={entry.slug}>
              <Link href={`/docs/${entry.slug}`}>{entry.title}</Link>
              <span> — {entry.blurb}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="setup">
        <h2 id="setup">Working examples</h2>
        <p>
          Source-backed examples for Python, TypeScript and raw HTTP are in the{' '}
          <Link href="/setup">integration setup hub</Link>. Every snippet reads the key from an
          environment variable.
        </p>
      </section>
    </DocsShell>
  );
}
