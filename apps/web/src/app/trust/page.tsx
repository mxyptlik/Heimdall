import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import {
  Lede,
  Notice,
  PageHero,
  PageSection,
  PageTitle,
  SectionTitle,
} from '@/components/page-primitives';
import { ISSUES_URL } from '@/lib/site-links';

export const metadata = {
  title: 'Trust and your data',
  description:
    'What Heimdall keeps, who else sees your messages, how it is protected, and what is not ready yet.',
  alternates: { canonical: '/trust' },
};

const STORED: readonly string[] = [
  'People: the email address and permanent id Google gives us, workspaces, roles and invitations.',
  'Keys: a fingerprint of each key, its last characters, its limits, and every change made to it.',
  'Requests: the key, the models considered, the one that answered, the kind of work, time, tokens and cost.',
  'Conversations: a fingerprint that keeps one on the same model. It is deleted 30 days after the last use.',
  'Connections: the provider keys you save, encrypted by the server, with their last characters and what each provider says about usage and models.',
  'Judging, if a workspace turns it on: a verdict and its cost for each judged request, not the text.',
];

const PASSES: readonly { readonly title: string; readonly detail: string }[] = [
  {
    title: 'The model that answers',
    detail:
      'With no connections of your own, your messages go through OpenRouter to the company that runs the chosen model. With connections, they go to the provider you connected, and to whoever it passes them on to. Some of those companies store or train on what they get. One switch makes a workspace use only those that say they neither keep nor train on it.',
  },
  {
    title: 'The model that reads the kind of work',
    detail:
      'If the person who runs the server turned this on, your latest messages also go to a small model that says what kind of work it is. The switch above does not cover it.',
  },
  {
    title: 'A judge of finished answers',
    detail:
      'Off unless the server and then the workspace turn it on. For a sample of requests that use auto, the latest message, a little of what came before and the answer go through OpenRouter to one named host, which is told not to collect them. A filter removes keys and passwords that are easy to spot, and can miss some. The switch above does not cover it.',
  },
  {
    title: 'Answers, for 24 hours',
    detail:
      'Only if your program sends an Idempotency-Key. The answer is kept so that a repeated request is not charged twice, then deleted.',
  },
];

const PROTECTED: readonly { readonly title: string; readonly detail: string }[] = [
  {
    title: 'No passwords',
    detail: 'People sign in with Google. There is no Heimdall password to steal.',
  },
  {
    title: 'Keys cannot be read back',
    detail: 'A key is shown once. Each can have an expiry, a spending limit and its own models.',
  },
  {
    title: 'Workspaces are separate',
    detail: 'The server checks who is asking on every request. Hiding a button is never the lock.',
  },
  {
    title: 'You can leave',
    detail:
      'You can delete your account, and an owner can delete a workspace. Its keys stop at once, and its log is erased within minutes, or a day if a cost is still being checked.',
  },
  {
    title: 'Spending stops at the cap',
    detail: 'The most a call could cost is set aside first. Over the cap, nothing is sent.',
  },
];

const NOT_YET: readonly string[] = [
  'Nobody outside the project has checked its security. There are no certificates.',
  'The log of requests has no end date. It is kept until its workspace is deleted.',
  'A key cannot be limited to certain internet addresses.',
];

function Facts({
  facts,
}: {
  facts: readonly { readonly title: string; readonly detail: string }[];
}) {
  return (
    <dl className="max-w-[72ch] space-y-4">
      {facts.map((fact) => (
        <div key={fact.title}>
          <dt className="font-semibold">{fact.title}</dt>
          <dd className="text-muted">{fact.detail}</dd>
        </div>
      ))}
    </dl>
  );
}

export default function TrustPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Trust and your data</PageTitle>
        <Lede>What Heimdall keeps, who else sees your messages, and what is not ready yet.</Lede>
        <div className="mt-6">
          <Notice role="note">
            Each Heimdall server is run by someone: your company, or you. They hold the data and can
            see all of it.
          </Notice>
        </div>
      </PageHero>

      <PageSection labelledBy="stored">
        <SectionTitle id="stored">What is kept</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {STORED.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <p className="mt-4 max-w-[72ch]">
          What you ask and what a model answers are not in the log.
        </p>
      </PageSection>

      <PageSection labelledBy="messages">
        <SectionTitle id="messages">Where your messages go</SectionTitle>
        <Facts facts={PASSES} />
      </PageSection>

      <PageSection labelledBy="protected">
        <SectionTitle id="protected">How it is protected</SectionTitle>
        <Facts facts={PROTECTED} />
      </PageSection>

      <PageSection labelledBy="not-yet">
        <SectionTitle id="not-yet">Not there yet</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          {NOT_YET.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <p className="mt-4 max-w-[72ch]">
          Read the <Link href="/legal/privacy">privacy notice</Link>, or{' '}
          <a href={ISSUES_URL}>ask a question on GitHub</a>.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
