import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { Actions, ButtonLink, Lede, PageSection } from '@/components/page-primitives';

export const metadata = { title: 'Platform access', robots: { index: false, follow: false } };

/**
 * The operator-denied screen. It distinguishes "you are not an operator" from "the
 * gateway could not be reached", because conflating the two would tell a legitimate
 * operator their account is wrong when the service is simply down.
 */
export default async function PlatformAccessPage({
  searchParams,
}: {
  searchParams: Promise<{ reason?: string }>;
}) {
  const unavailable = (await searchParams).reason === 'unavailable';
  return (
    <SiteChrome>
      <PageSection>
        <h1 className="mb-4 font-display text-[clamp(1.75rem,3.5vw,2.6rem)] font-normal leading-[1.2] tracking-[-0.02em] text-ink [text-wrap:balance]">
          {unavailable
            ? 'Platform access could not be checked.'
            : 'This account does not have platform access.'}
        </h1>
        <Lede>
          {unavailable
            ? 'The gateway is unavailable. No administrator data has been loaded. Try again when the service is reachable.'
            : 'Workspace access and platform administration are separate permissions. Signing in again does not grant administrator access. Ask the deployment owner to check your account’s explicit platform grant.'}
        </Lede>
        <Actions>
          <ButtonLink href="/console">Go to your workspace</ButtonLink>
          <Link href="/admin">Check platform access again</Link>
          <Link href="/support">Get support</Link>
        </Actions>
      </PageSection>
    </SiteChrome>
  );
}
