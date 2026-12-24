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

export const metadata = {
  title: 'Integration setup',
  description:
    'Connect the OpenAI or Anthropic client you already use, or a coding agent, to Heimdall.',
  alternates: { canonical: '/setup' },
};

const PREREQUISITES: readonly string[] = [
  'Sign in on the workspaces page with the Google account that was invited.',
  'Create an API key. Set its spending limit and expiry, and save it on your server: it is shown once.',
  'On the same page, choose which models may be used, or allow them all.',
];

export default function SetupPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Ship your first routed request.</PageTitle>
        <Lede>
          Keep the client you already use. Point it at Heimdall, ask for the model auto, and the
          reply tells you which model answered.
        </Lede>
        <Actions>
          <ButtonLink href="/workspaces">Open your workspace</ButtonLink>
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
            Set <code>HEIMDALL_BASE_URL</code> and <code>HEIMDALL_API_KEY</code> on your server. The
            first is the address of your Heimdall server, not of this website. The person who runs
            it can tell you. Use a new idempotency key for each new request, and the same one only
            to retry it.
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

      <PageSection labelledBy="examples">
        <SectionTitle id="examples">Make your first request</SectionTitle>
        <p className="mb-4">These use the official OpenAI client, unchanged.</p>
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

      <PageSection labelledBy="agents">
        <SectionTitle id="agents">Coding agents</SectionTitle>
        <p className="max-w-[72ch]">
          Claude Code, Codex, OpenCode and other agents that let you set a server address need no
          code at all. See the <Link href="/docs/guides/recipes#coding-agents">recipes</Link>.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
