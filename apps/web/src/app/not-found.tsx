import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';

export default function NotFound() {
  return (
    <SiteChrome>
      <section className="heimdall-system-state">
        <h1>That page isn’t here.</h1>
        <p>
          The address may have changed. Start from the documentation or return to your workspace.
        </p>
        <div className="heimdall-actions">
          <Link className="heimdall-button" href="/docs">
            Open the documentation
          </Link>
          <Link href="/workspaces">Go to your workspace</Link>
        </div>
      </section>
    </SiteChrome>
  );
}
