import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { Lede, PageHero, PageSection, PageTitle, SectionTitle } from '@/components/page-primitives';

export const metadata = {
  title: 'Trust and data boundaries',
  alternates: { canonical: '/trust' },
};

const STORED: readonly string[] = [
  'A link to your identity provider and the profile fields you enter.',
  'Workspace memberships, applications, policy versions and key metadata.',
  'Request metadata for routing: the decision, selected and actual model, timing, status and cost certainty.',
  'Support tickets you submit and the replies on them.',
];

const NEVER: readonly { readonly title: string; readonly detail: string }[] = [
  {
    title: 'Passwords',
    detail:
      'Credential verification, reset and 2FA belong to our identity provider. We never hold a password.',
  },
  {
    title: 'Provider keys in readable form',
    detail:
      'Your connection secret is sealed with authenticated encryption and never returned by any API.',
  },
  {
    title: 'API-key secrets',
    detail: 'Only a hash is stored; the secret is shown exactly once.',
  },
  {
    title: 'Prompt or completion content',
    detail: 'Routing metadata is not a transcript, and the activity record carries none.',
  },
];

const ENFORCED: readonly { readonly title: string; readonly detail: string }[] = [
  {
    title: 'BYOK by default',
    detail:
      'Bring your own provider keys. Platform-funded inference is a separate, opt-in mode with no implicit fallback.',
  },
  {
    title: 'Tenant isolation',
    detail: 'Every read and write is scoped server-side. An id is never sufficient authorization.',
  },
  {
    title: 'Separate operator access',
    detail: 'Platform administration is a distinct permission domain, never a workspace role.',
  },
  {
    title: 'Retention you set',
    detail:
      'Activity and audit windows are enforced on every read, and a deletion request removes workspace data for real.',
  },
  {
    title: 'Secrets stay out of logs, audits and diagnostics',
    detail: 'A redaction filter strips them at write time.',
  },
];

export default function TrustPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Trust and data boundaries</PageTitle>
        <Lede>Exactly what we store, what we never store, and how it is enforced.</Lede>
      </PageHero>

      <PageSection labelledBy="stored">
        <SectionTitle id="stored">What we store</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {STORED.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </PageSection>

      <PageSection labelledBy="not-stored">
        <SectionTitle id="not-stored">What we never store</SectionTitle>
        <dl className="max-w-[72ch] space-y-4">
          {NEVER.map((item) => (
            <div key={item.title}>
              <dt className="font-semibold">{item.title}</dt>
              <dd className="text-muted">{item.detail}</dd>
            </div>
          ))}
        </dl>
      </PageSection>

      <PageSection labelledBy="boundaries">
        <SectionTitle id="boundaries">How it is enforced</SectionTitle>
        <dl className="max-w-[72ch] space-y-4">
          {ENFORCED.map((item) => (
            <div key={item.title}>
              <dt className="font-semibold">{item.title}</dt>
              <dd className="text-muted">{item.detail}</dd>
            </div>
          ))}
        </dl>
      </PageSection>

      <PageSection labelledBy="diagnostics">
        <SectionTitle id="diagnostics">Diagnostics</SectionTitle>
        <p className="max-w-[72ch]">
          A redacted diagnostic bundle is available from the console and is never uploaded
          automatically — you decide whether to share it. See <Link href="/status">status</Link> for
          availability and <Link href="/support">support</Link> to reach us.
        </p>
      </PageSection>

      <PageSection labelledBy="legal">
        <SectionTitle id="legal">Legal</SectionTitle>
        <p>
          Read the <Link href="/legal/privacy">privacy notice</Link> and the{' '}
          <Link href="/legal/terms">terms of service</Link>.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
