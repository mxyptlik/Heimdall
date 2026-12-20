import { notFound } from 'next/navigation';
import { SiteChrome } from '@/components/site-chrome';
import { Lede, PageHero, PageSection, PageTitle, SectionTitle } from '@/components/page-primitives';
import { PLACEHOLDER_SUPPORT_EMAIL } from '@/lib/site-links';

const LEGAL: Record<
  string,
  { title: string; lede: string; sections: readonly { heading: string; body: string }[] }
> = {
  privacy: {
    title: 'Privacy',
    lede: 'What we collect, why, and what we never collect.',
    sections: [
      {
        heading: 'What we store',
        body: 'The account, workspace and routing metadata needed to run the service: your identity link, the profile fields you enter, your memberships and applications, and per-request routing metadata such as the selected model, timing and cost certainty.',
      },
      {
        heading: 'What we never store',
        body: 'Passwords — verification, reset and 2FA belong to our identity provider. Provider keys in readable form — your connection secret is sealed with authenticated encryption and never returned by any API. API-key secrets — only a hash is kept. Prompt or completion content in the activity record.',
      },
      {
        heading: 'Retention and deletion',
        body: 'Activity and audit retention windows are configurable per workspace and enforced on every read. A deletion request removes workspace data rather than hiding it.',
      },
      {
        heading: 'Contact',
        body: 'Questions about this notice or a data request: the address below.',
      },
    ],
  },
  terms: {
    title: 'Terms',
    lede: 'The agreement between you and Heimdall.',
    sections: [
      {
        heading: 'What Heimdall is',
        body: 'A model-routing gateway. It selects a model and the tools to expose for each request under the policy you configure, and returns the decision with its reasons. Your application keeps control of execution and conversation history.',
      },
      {
        heading: 'Your responsibilities',
        body: 'You keep ownership of your prompts, your provider credentials and your application. You are responsible for the requests you send and for holding the rights to the content you route through the service.',
      },
      {
        heading: 'Availability and changes',
        body: 'Current availability is described on the status page. Either party may end the agreement with notice.',
      },
    ],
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
      <PageHero>
        <PageTitle>{entry.title}</PageTitle>
        <Lede>{entry.lede}</Lede>
      </PageHero>

      {entry.sections.map((section) => (
        <PageSection key={section.heading} labelledBy={section.heading}>
          <SectionTitle id={section.heading}>{section.heading}</SectionTitle>
          <p className="max-w-[72ch]">
            {section.body}
            {section.heading === 'Contact' ? (
              <>
                {' '}
                <a href={`mailto:${PLACEHOLDER_SUPPORT_EMAIL}`}>{PLACEHOLDER_SUPPORT_EMAIL}</a>.
              </>
            ) : null}
          </p>
        </PageSection>
      ))}
    </SiteChrome>
  );
}
