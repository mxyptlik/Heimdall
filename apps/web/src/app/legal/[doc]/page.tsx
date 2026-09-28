import { notFound } from 'next/navigation';
import { SiteChrome } from '@/components/site-chrome';
import Link from 'next/link';

const LEGAL: Record<string, { title: string; body: string }> = {
  privacy: {
    title: 'Privacy',
    body: 'The reviewed privacy notice has not been published. Before using a deployed service with personal or sensitive information, obtain its approved privacy notice from the deployment owner.',
  },
  terms: {
    title: 'Terms',
    body: 'The reviewed terms have not been published. This pre-release page does not establish a commercial offer, subscription price or binding service agreement.',
  },
};

export function generateStaticParams() {
  return Object.keys(LEGAL).map((doc) => ({ doc }));
}

export async function generateMetadata({ params }: { params: Promise<{ doc: string }> }) {
  const { doc } = await params;
  const entry = LEGAL[doc];
  return entry
    ? { title: entry.title, alternates: { canonical: `/legal/${doc}` } }
    : { title: 'Not found' };
}

export default async function LegalPage({ params }: { params: Promise<{ doc: string }> }) {
  const { doc } = await params;
  const entry = LEGAL[doc];
  if (!entry) notFound();
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>{entry.title}</h1>
        <p className="heimdall-lede">{entry.body}</p>
        <div className="heimdall-notice" role="status">
          Awaiting review and approval. This page is not an approved legal notice.
        </div>
        <p>
          <Link href="/trust">Read the technical data boundaries</Link> or{' '}
          <Link href="/support">contact the deployment owner</Link> for approved legal information.
        </p>
      </section>
    </SiteChrome>
  );
}
