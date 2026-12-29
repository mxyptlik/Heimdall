import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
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
import { ISSUES_URL } from '@/lib/site-links';

export const metadata = {
  title: 'Support',
  description: 'What to do when you cannot sign in, a request is refused, or something is broken.',
  alternates: { canonical: '/support' },
};

const INCLUDE: readonly string[] = [
  'What you expected, and what happened instead.',
  'The error code, if there was one.',
  'Which agent or client you use.',
];

export default function SupportPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Let&apos;s get you unstuck.</PageTitle>
        <Lede>
          Start with the troubleshooting guide. If that does not help, ask the person who runs your
          Heimdall server, or report a problem on GitHub.
        </Lede>
        <Actions>
          <ButtonLink href="/docs/guides/troubleshooting">Troubleshooting</ButtonLink>
          <ButtonLink href={ISSUES_URL} variant="secondary">
            Report a problem on GitHub
          </ButtonLink>
        </Actions>
      </PageHero>

      <PageSection labelledBy="locked-out">
        <SectionTitle id="locked-out">If you cannot sign in</SectionTitle>
        <p className="max-w-[72ch]">
          Use the exact Google account that was invited. If you have no invitation, ask an owner or
          admin of the workspace for one. If you lost the Google account itself, recover it with
          Google.
        </p>
      </PageSection>

      <PageSection labelledBy="refused">
        <SectionTitle id="refused">If a request was refused</SectionTitle>
        <p className="max-w-[72ch]">
          The reply has a code, such as a spending limit or a model you do not allow. The{' '}
          <Link href="/docs/reference/errors">error reference</Link> says what each one means and
          whether to try again.
        </p>
      </PageSection>

      <PageSection labelledBy="what-to-include">
        <SectionTitle id="what-to-include">What to put in a report</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {INCLUDE.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <div className="mt-6">
          <Notice role="note">
            Everyone can read a report on GitHub. Never put in a key, a password or private
            messages.
          </Notice>
        </div>
      </PageSection>
    </SiteChrome>
  );
}
