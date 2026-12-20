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
import { PLACEHOLDER_SUPPORT_EMAIL } from '@/lib/site-links';

export const metadata = { title: 'Support', alternates: { canonical: '/support' } };

const INCLUDE: readonly string[] = [
  'The request id from your activity list, if the problem was an inference call.',
  'What you expected and what happened instead.',
  'Never an API key, a provider key, a password or any other secret.',
];

/**
 * Public support entry. A ticket needs a verified session, so the public action is
 * to sign in; this page never fabricates a working support address.
 */
export default function SupportPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Let&apos;s get you unstuck.</PageTitle>
        <Lede>
          Support is available to signed-in customers. Raise a ticket from your workspace console
          and replies appear there; replying to a resolved ticket reopens it.
        </Lede>
        <Actions>
          <ButtonLink href="/signin?returnTo=/console/support">Sign in to open a ticket</ButtonLink>
          <ButtonLink href="/docs/guides/troubleshooting" variant="secondary">
            Troubleshooting
          </ButtonLink>
        </Actions>
      </PageHero>

      <PageSection labelledBy="locked-out">
        <SectionTitle id="locked-out">If you cannot sign in</SectionTitle>
        <p className="max-w-[72ch]">
          For email/password accounts, choose Forgot password on the sign-in page. For Google or
          GitHub accounts, recover access with that provider. If neither works, email{' '}
          <a href={`mailto:${PLACEHOLDER_SUPPORT_EMAIL}`}>{PLACEHOLDER_SUPPORT_EMAIL}</a> from the
          address on the account.
        </p>
      </PageSection>

      <PageSection labelledBy="what-to-include">
        <SectionTitle id="what-to-include">What to include</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {INCLUDE.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <div className="mt-6">
          <Notice role="note">
            Support roles see tickets only — never your keys, your model configuration or your
            policy.
          </Notice>
        </div>
      </PageSection>

      <PageSection labelledBy="policy">
        <SectionTitle id="policy">Policy and budget refusals</SectionTitle>
        <p className="max-w-[72ch]">
          A refused request names the gate that fired, such as a quality floor, a latency ceiling,
          an egress rule or a budget cap. The{' '}
          <Link href="/docs/reference/errors">error reference</Link> lists each one with its
          recovery step.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
