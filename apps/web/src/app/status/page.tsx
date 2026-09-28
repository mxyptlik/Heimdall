import { SiteChrome } from '@/components/site-chrome';
import Link from 'next/link';

export const metadata = { title: 'Status', alternates: { canonical: '/status' } };

export default function StatusPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>Status</h1>
        <p className="heimdall-lede">
          This is a pre-release build. There is no public uptime record to report and none is
          implied; internal metrics are redacted and served privately.
        </p>
        <div className="heimdall-notice" role="status">
          No service-level commitment is made for this build.
        </div>
        <p>
          For your configured deployment, the Connections screen reports service readiness. A
          reachable gateway and a live-ready model route are different checks.
        </p>
        <div className="heimdall-actions">
          <Link className="heimdall-button heimdall-button--secondary" href="/console/connections">
            Check workspace readiness
          </Link>
          <Link href="/support">Get support</Link>
        </div>
      </section>
    </SiteChrome>
  );
}
