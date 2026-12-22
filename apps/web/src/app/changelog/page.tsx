import { SiteChrome } from '@/components/site-chrome';
import { Lede, PageHero, PageSection, PageTitle, SectionTitle } from '@/components/page-primitives';

export const metadata = { title: 'Changelog', alternates: { canonical: '/changelog' } };

interface Release {
  readonly version: string;
  readonly date: string;
  readonly highlights: readonly string[];
}

const RELEASES: readonly Release[] = [
  {
    version: 'v1.4.0',
    date: '2026-09-20',
    highlights: [
      'Provider connections: bring your own keys with sealed storage and per-connection rotation.',
      'Route preview shows excluded candidates and the reason each one was removed.',
      'Usage keeps estimated, reserved, confirmed and uncertain spend as separate figures.',
    ],
  },
  {
    version: 'v1.3.0',
    date: '2026-08-28',
    highlights: [
      'Policy diffing: compare any two published versions field by field.',
      'Support centre with public replies and operator-only internal notes.',
      'Workspace retention windows for activity and audit records.',
    ],
  },
  {
    version: 'v1.2.0',
    date: '2026-08-02',
    highlights: [
      'Python and TypeScript SDKs on one canonical request and result shape.',
      'Streaming with cooperative cancellation and real stop propagation.',
      'Diagnostic bundle export, redacted and never uploaded automatically.',
    ],
  },
];

export default function ChangelogPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Changelog</PageTitle>
        <Lede>Everything we ship to the gateway, the SDKs and the console.</Lede>
      </PageHero>

      {RELEASES.map((release) => (
        <PageSection key={release.version} labelledBy={release.version}>
          <SectionTitle id={release.version}>
            {release.version} · {release.date}
          </SectionTitle>
          <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
            {release.highlights.map((highlight) => (
              <li key={highlight}>{highlight}</li>
            ))}
          </ul>
        </PageSection>
      ))}
    </SiteChrome>
  );
}
