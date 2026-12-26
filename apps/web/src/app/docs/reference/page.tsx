import Link from 'next/link';
import { DocsShell } from '@/components/docs-shell';
import { loadDocs } from '@/lib/docs';

export const metadata = {
  title: 'API reference',
  description: 'The addresses Heimdall answers, in the OpenAI and Anthropic formats.',
  alternates: { canonical: '/docs/reference' },
};

const ADDRESSES: readonly (readonly [string, string])[] = [
  ['POST /v1/chat/completions', 'OpenAI Chat clients'],
  ['POST /v1/responses', 'OpenAI Responses clients, such as Codex'],
  ['POST /v1/messages', 'Anthropic clients, such as Claude Code'],
  ['GET /v1/models', 'The models and model names you can ask for'],
  ['GET /v1/requests', 'The log of requests'],
  ['GET /v1/requests/{id}', 'One request: the models considered, the reason and the cost'],
  ['POST /v1/requests/{id}/outcome', 'Report how it turned out'],
  ['GET /v1/usage', 'What was spent and what is left'],
];

const PAGES: readonly { slug: string; title: string; blurb: string }[] = [
  {
    slug: 'concepts/routing',
    title: 'How a model is chosen',
    blurb: 'The four steps, and when a conversation moves.',
  },
  {
    slug: 'concepts/policies',
    title: 'The rules you set',
    blurb: 'Models, keys, limits and people.',
  },
  {
    slug: 'concepts/connections',
    title: 'Your own provider accounts',
    blurb: 'What you can connect, and who pays.',
  },
  {
    slug: 'concepts/activity-and-cost',
    title: 'Cost and the log',
    blurb: 'How money is held and counted, and what the log shows.',
  },
  {
    slug: 'concepts/idempotency-and-streaming',
    title: 'Safe retries and streaming',
    blurb: 'How a repeated request is charged once.',
  },
  {
    slug: 'reference/errors',
    title: 'Errors',
    blurb: 'Every error code and whether to try again.',
  },
];

export default function ApiReferencePage() {
  const existing = new Set(loadDocs().map((doc) => doc.slug));
  const links = PAGES.filter((entry) => existing.has(entry.slug));

  return (
    <DocsShell activeSlug="reference">
      <section className="heimdall-hero">
        <h1>API reference</h1>
        <p className="heimdall-lede">
          Heimdall accepts the OpenAI and Anthropic formats, so the clients and agents you already
          have work unchanged.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="addresses">
        <h2 id="addresses">Addresses</h2>
        <table>
          <caption>What each address is for</caption>
          <thead>
            <tr>
              <th scope="col">Address</th>
              <th scope="col">Use</th>
            </tr>
          </thead>
          <tbody>
            {ADDRESSES.map(([address, use]) => (
              <tr key={address}>
                <td>
                  <code>{address}</code>
                </td>
                <td>{use}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p>
          Send your key as <code>Authorization: Bearer</code>. Anthropic clients may send it as{' '}
          <code>x-api-key</code>.
        </p>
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
          The <Link href="/setup">setup page</Link> has working examples for Python and TypeScript.
        </p>
      </section>
    </DocsShell>
  );
}
