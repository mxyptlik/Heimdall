import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { Lede, PageHero, PageSection, PageTitle, SectionTitle } from '@/components/page-primitives';

export const metadata = { title: 'Self-host', alternates: { canonical: '/self-host' } };

const NEEDS: readonly string[] = [
  'Node.js and pnpm for the gateway, or a compiled build output.',
  'PostgreSQL. Migrations run forward from a base state and apply cleanly to a fresh schema.',
  'Account authentication and session configuration. Email/password is supported; an OIDC provider adds federated sign-in.',
  'A model provider connection for live inference. It is optional — without one, readiness correctly reports not ready.',
  'A configured classifier and evidence-backed model catalog for live routing. Booting the service is not routing readiness.',
];

const NOT_NEEDED: readonly string[] = [
  'No Redis, queue broker or object store is required to boot.',
  'No third-party analytics vendor; analytics are first-party and off by default.',
  'No payment provider; billing is a self-contained demonstration.',
  'No outbound mail until a recipient and sender are configured.',
];

export default function SelfHostPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Your gateway. Your environment.</PageTitle>
        <Lede>
          Run the gateway and PostgreSQL in your own environment, with forward-only database
          migrations. You control the deployment and configure the services used for live routing.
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

      <PageSection labelledBy="not-needed">
        <SectionTitle id="not-needed">What it does not need</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {NOT_NEEDED.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </PageSection>

      <PageSection labelledBy="config">
        <SectionTitle id="config">Configuration</SectionTitle>
        <p className="max-w-[72ch]">
          Start with{' '}
          <code className="rounded-sm bg-surface-sunken px-1.5 py-0.5 text-sm">.env.example</code>{' '}
          and the repository&apos;s environment guide. Keep real secrets in your secret storage. A
          gateway with no connection wrapping material still starts — it refuses a connection
          creation with a clear message instead of falling back to plaintext.
        </p>
      </PageSection>

      <PageSection labelledBy="local-endpoint">
        <SectionTitle id="local-endpoint">Connect a private model endpoint</SectionTitle>
        <p className="max-w-[72ch]">
          A hosted endpoint may not target loopback, private, link-local or metadata addresses, in
          either IPv4 or IPv6 form, which protects the gateway from being used as an SSRF pivot. An
          OpenAI-compatible endpoint on a private network is supported through a provider connection
          that requires the explicit private-network consent flag.
        </p>
      </PageSection>

      <PageSection labelledBy="next">
        <SectionTitle id="next">Next</SectionTitle>
        <p>
          <Link href="/setup">Integration setup</Link> covers the client side; the{' '}
          <Link href="/docs/getting-started">getting-started guide</Link> covers the gateway itself.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
