import { SiteChrome } from '@/components/site-chrome';

export const metadata = { title: 'Changelog', alternates: { canonical: '/changelog' } };

export default function ChangelogPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>Changelog</h1>
        <p className="heimdall-lede">
          Follow published Heimdall releases and changes to the gateway, SDKs and integrations.
          There are no published release entries yet.
        </p>
        <div className="heimdall-notice" role="status">
          No releases have been published. Packages and images are not distributed until the license
          decision and release authorization.
        </div>
      </section>
    </SiteChrome>
  );
}
