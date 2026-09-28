import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';

export const metadata = { title: 'Platform access', robots: { index: false, follow: false } };

export default async function PlatformAccessPage({
  searchParams,
}: {
  searchParams: Promise<{ reason?: string }>;
}) {
  const unavailable = (await searchParams).reason === 'unavailable';
  return (
    <SiteChrome>
      <section className="heimdall-section">
        <h1>
          {unavailable
            ? 'Platform access could not be checked.'
            : 'This account does not have platform access.'}
        </h1>
        <p className="heimdall-lede">
          {unavailable
            ? 'The gateway is unavailable. No administrator data has been loaded. Try again when the service is reachable.'
            : 'Workspace access and platform administration are separate permissions. Signing in again does not grant administrator access. Ask the deployment owner to check your account’s explicit platform grant.'}
        </p>
        <div className="heimdall-actions">
          <Link className="heimdall-button" href="/console">
            Go to your workspace
          </Link>
          <Link href="/admin">Check platform access again</Link>
          <Link href="/support">Get support</Link>
        </div>
      </section>
    </SiteChrome>
  );
}
