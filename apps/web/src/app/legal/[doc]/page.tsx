import { notFound } from 'next/navigation';
import { SiteChrome } from '@/components/site-chrome';
import {
  Lede,
  Notice,
  PageHero,
  PageSection,
  PageTitle,
  SectionTitle,
} from '@/components/page-primitives';

const LEGAL: Record<
  string,
  { title: string; lede: string; sections: readonly { heading: string; body: string }[] }
> = {
  privacy: {
    title: 'Privacy',
    lede: 'What a Heimdall server keeps about you, and who else sees it.',
    sections: [
      {
        heading: 'Who holds your data',
        body: 'Whoever runs the Heimdall server you use. The project itself does not receive it.',
      },
      {
        heading: 'What is kept',
        body: 'Your Google email address and permanent Google id, your workspaces and roles, a fingerprint of each API key and its settings, and a record of each request: the key, the models considered, the one that answered, the kind of work, time, tokens and cost. Provider keys you connect are stored encrypted.',
      },
      {
        heading: 'Your messages',
        body: 'They are passed to OpenRouter, or to the provider you connected, and to the company that runs the chosen model, under their own terms. If the server has a task reader, a second model also sees the latest messages. If your workspace turns on judging, a sample of messages and answers also goes through OpenRouter to the judge’s host. Heimdall does not put messages or answers in its log. If your program sends an Idempotency-Key, the answer is kept for 24 hours and then deleted.',
      },
      {
        heading: 'How long it is kept',
        body: 'Conversation fingerprints are deleted 30 days after the last use. Accounts and request records are kept until you delete them. Deleting a workspace erases its keys and request records, usually within minutes and at most about a day later. Deleting your account erases your email address and Google id; requests made with your keys stay in the workspace without your name. If signing up gave you a workspace, a fingerprint of your Google id is kept for 30 days so that starting over does not give a new amount to spend. Copies in backups made by the person who runs the server are up to them.',
      },
      {
        heading: 'Cookies',
        body: 'One cookie keeps you signed in, and a short-lived one protects the sign-in itself. Your browser also remembers your light or dark theme and code language. There is no tracking and no advertising.',
      },
    ],
  },
  terms: {
    title: 'Terms',
    lede: 'What to expect when you use Heimdall.',
    sections: [
      {
        heading: 'What Heimdall is',
        body: 'Software that picks an AI model for each request and passes the request on. It is an early version, offered as it is, without a promise that it works, saves money or gives good answers.',
      },
      {
        heading: 'What you are responsible for',
        body: 'The requests you send, your right to send what is in them, keeping your keys secret, and checking the answers before you rely on them.',
      },
      {
        heading: 'Other companies',
        body: 'Models are run by other companies, reached through OpenRouter or a provider you connect. Their terms apply to what they receive.',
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
    ? { title: entry.title, description: entry.lede, alternates: { canonical: `/legal/${doc}` } }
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
        <div className="mt-6">
          <Notice role="note">A draft. No lawyer has checked it.</Notice>
        </div>
      </PageHero>

      {entry.sections.map((section, index) => (
        <PageSection key={section.heading} labelledBy={`part-${index + 1}`}>
          <SectionTitle id={`part-${index + 1}`}>{section.heading}</SectionTitle>
          <p className="max-w-[72ch]">{section.body}</p>
        </PageSection>
      ))}
    </SiteChrome>
  );
}
