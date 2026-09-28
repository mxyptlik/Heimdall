import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { CodeBlock } from '@/components/code-block';
import { CodeTabs } from '@/components/code-tabs';
import { loadExample } from '@/lib/examples';

export const metadata = { title: 'Integration setup', alternates: { canonical: '/setup' } };

export default function SetupPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>One gateway. Your application.</h1>
        <p className="heimdall-lede">
          Connect from Python, TypeScript or an OpenAI-compatible client. Keep your agent loop,
          retrieval and tools where they are.
        </p>
        <div className="heimdall-actions">
          <Link className="heimdall-button" href="/console">
            Open your workspace
          </Link>
          <Link href="/docs/getting-started">Read the full setup guide</Link>
        </div>
      </section>
      <section className="heimdall-section" aria-labelledby="prereq">
        <h2 id="prereq">Before your first call</h2>
        <ol>
          <li>Create a workspace and an application for your workload.</li>
          <li>Publish a policy and copy its actual reference.</li>
          <li>Issue a scoped API key and save its one-time secret on your server.</li>
          <li>
            Add your provider connection. Confirm the catalog and classifier are ready for your
            policy.
          </li>
        </ol>
        <p>
          Set <code>HEIMDALL_BASE_URL</code>, <code>HEIMDALL_API_KEY</code> and{' '}
          <code>HEIMDALL_POLICY_REF</code> in your application environment. Use a new idempotency
          key for new work; reuse that key only when retrying the same request.
        </p>
        <p className="heimdall-notice">
          The SDKs are not yet published to registries. Python can be installed from the repository.
          TypeScript currently requires the pnpm workspace or a rehearsed package build that also
          supplies its contracts dependency. Registry links will be added after release approval.
        </p>
      </section>
      <section className="heimdall-section" aria-labelledby="sdk-examples">
        <h2 id="sdk-examples">Make your first request</h2>
        <p>
          Python installs from the repository root. TypeScript examples run in a server package in
          this pnpm workspace; the quickstart explains the contracts dependency. The awaited Python
          facade is instantiated directly, rather than used as an async context manager.
        </p>
        <CodeBlock language="bash" code="python -m pip install ./sdk/python" />
        <CodeTabs
          samples={[
            {
              id: 'python',
              label: 'Python',
              language: 'python',
              code: loadExample('python-first-request.py'),
            },
            {
              id: 'python-async',
              label: 'Python async',
              language: 'python',
              code: loadExample('python-async-request.py'),
            },
            {
              id: 'typescript',
              label: 'TypeScript',
              language: 'typescript',
              code: loadExample('typescript-first-request.ts'),
            },
          ]}
        />
        <div className="heimdall-actions">
          <Link href="/docs/guides/quickstart-python">Python installation and streaming</Link>
          <Link href="/docs/guides/quickstart-typescript">
            TypeScript workspace setup and streaming
          </Link>
        </div>
      </section>
      <section className="heimdall-section">
        <h2>Existing OpenAI clients</h2>
        <p>
          Point your server-side client at Heimdall&apos;s compatibility base URL and use a Heimdall
          API key. The application must have a valid policy and provider connection. Compatibility
          does not expose the native routing decision; use the native API when you need selected
          tools, reasons or prepared routes.
        </p>
        <Link href="/docs/guides/recipes">Integration recipes, including DeepSeek Harness</Link>
      </section>
    </SiteChrome>
  );
}
