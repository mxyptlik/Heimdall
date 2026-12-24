import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { Lede, PageHero, PageSection, PageTitle, SectionTitle } from '@/components/page-primitives';

export const metadata = {
  title: 'Self-host',
  description: 'What you need to run Heimdall on your own computer or server.',
  alternates: { canonical: '/self-host' },
};

const NEEDS: readonly string[] = [
  'Python 3.12 with uv.',
  'PostgreSQL 16. Heimdall creates and updates its own tables.',
  'An OpenRouter key, which pays for the models.',
  'A spending cap. Heimdall will not start without one.',
];

const OPTIONAL: readonly string[] = [
  'A Google sign-in client, for the workspace pages. Without it, use the one key in the settings.',
  'A mail service, to email invitations.',
  'A small model that reads what kind of task each request is. Each reading is a paid call.',
];

export default function SelfHostPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Your gateway. Your environment.</PageTitle>
        <Lede>
          Run Heimdall on your own computer or server. It is one Python program and one PostgreSQL
          database.
        </Lede>
      </PageHero>

      <PageSection labelledBy="requirements">
        <SectionTitle id="requirements">What it needs</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {NEEDS.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </PageSection>

      <PageSection labelledBy="optional">
        <SectionTitle id="optional">What is optional</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {OPTIONAL.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </PageSection>

      <PageSection labelledBy="config">
        <SectionTitle id="config">Configuration</SectionTitle>
        <p className="max-w-[72ch]">
          Start with{' '}
          <code className="rounded-sm bg-surface-sunken px-1.5 py-0.5 text-sm">.env.example</code>{' '}
          and the{' '}
          <a href="https://github.com/mxyptlik/Heimdall/blob/master/apps/api/README.md">
            API guide
          </a>
          . Never commit real keys.
        </p>
      </PageSection>

      <PageSection labelledBy="next">
        <SectionTitle id="next">Next</SectionTitle>
        <p>
          <Link href="/setup">Integration setup</Link> covers the client side; the{' '}
          <Link href="/docs/getting-started">getting-started guide</Link> covers the first request.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
