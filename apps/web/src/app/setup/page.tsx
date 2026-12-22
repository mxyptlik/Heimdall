import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { CodePanes } from '@/components/code-panes';
import {
  Actions,
  ButtonLink,
  Lede,
  Notice,
  PageHero,
  PageSection,
  PageTitle,
  SectionTitle,
} from '@/components/page-primitives';
import { loadExample } from '@/lib/examples';
import { SDK_INSTALL } from '@/lib/site-links';

export const metadata = { title: 'Integration setup', alternates: { canonical: '/setup' } };

const PREREQUISITES: readonly string[] = [
  'Create a workspace and an application. The application pins the workload profile.',
  'Publish a policy version. A workspace policy can only narrow the platform baseline.',
  'Issue a scoped key. The secret is shown once; store it server-side.',
  'Add a provider connection (BYOK). Until one exists, readiness reports not ready.',
];

export default function SetupPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Ship your first routed request.</PageTitle>
        <Lede>
          One request shape across Python, TypeScript and raw HTTP. Heimdall returns the model it
          chose, the tools to expose and the reasons — your application keeps execution.
        </Lede>
        <Actions>
          <ButtonLink href="/console">Open the console</ButtonLink>
          <ButtonLink href="/docs/getting-started" variant="secondary">
            Getting started
          </ButtonLink>
        </Actions>
      </PageHero>

      <PageSection labelledBy="prereq">
        <SectionTitle id="prereq">Before the first request</SectionTitle>
        <ol className="max-w-[72ch] list-decimal space-y-2 pl-6">
          {PREREQUISITES.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ol>
        <div className="mt-6">
          <Notice role="note">
            Set <code>HEIMDALL_BASE_URL</code>, <code>HEIMDALL_API_KEY</code> and{' '}
            <code>HEIMDALL_POLICY_REF</code> in your application environment. Use a new idempotency
            key for new work; reuse that key only when retrying the same request.
          </Notice>
        </div>
      </PageSection>

      <PageSection labelledBy="install">
        <SectionTitle id="install">Install</SectionTitle>
        <div className="overflow-x-auto">
          <pre
            className="rounded-lg bg-surface-sunken p-4 text-sm leading-[1.8]"
            aria-label="Install commands"
            tabIndex={0}
          >
            <code>{`${SDK_INSTALL.python}\n${SDK_INSTALL.typescript}`}</code>
          </pre>
        </div>
      </PageSection>

      <PageSection labelledBy="sdk-examples">
        <SectionTitle id="sdk-examples">Make your first request</SectionTitle>
        <p className="mb-4">
          Python and TypeScript share one request shape and one result envelope.
        </p>
        <CodePanes
          samples={[
            { language: 'python', code: loadExample('python-first-request.py') },
            { language: 'python-async', code: loadExample('python-async-request.py') },
            { language: 'typescript', code: loadExample('typescript-first-request.ts') },
          ]}
        />
        <Actions>
          <Link href="/docs/guides/quickstart-python">Python quickstart</Link>
          <Link href="/docs/guides/quickstart-typescript">TypeScript quickstart</Link>
        </Actions>
      </PageSection>

      <PageSection labelledBy="compat">
        <SectionTitle id="compat">Existing OpenAI clients</SectionTitle>
        <p className="max-w-[72ch]">
          Point a server-side client at Heimdall&apos;s compatibility base URL and use a Heimdall
          API key. The application still needs a valid policy and a provider connection.
          Compatibility does not expose the native routing decision — use the native API when you
          need selected tools, reasons or prepared routes.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
