import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { Lede, PageHero, PageSection, PageTitle, SectionTitle } from '@/components/page-primitives';
import { serverAnswers } from '@/lib/workspace-api';

export const metadata = {
  title: 'Status',
  description: 'Whether the Heimdall server behind this website is answering.',
  alternates: { canonical: '/status' },
};

// Asked again on every visit, so it never shows an old answer.
export const dynamic = 'force-dynamic';

export default async function StatusPage() {
  const up = await serverAnswers();
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Status</PageTitle>
        <Lede>
          {up
            ? 'The Heimdall server behind this website is answering.'
            : 'The Heimdall server behind this website is not answering.'}
        </Lede>
      </PageHero>

      <PageSection labelledBy="scope">
        <SectionTitle id="scope">What this tells you</SectionTitle>
        <p className="max-w-[72ch]">
          This page asked the server just now. It does not check the database or the companies that
          run the models, and there is no history of past problems yet.
        </p>
        <p className="mt-4">
          Something still wrong? See <Link href="/support">support</Link>.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
