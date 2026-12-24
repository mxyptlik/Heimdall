import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import {
  Actions,
  ButtonLink,
  Lede,
  Notice,
  PageHero,
  PageSection,
  PageTitle,
  SectionTitle,
} from '@/components/page-primitives';

export const metadata = {
  title: 'Models',
  description:
    'What Heimdall knows about 300 AI models, where it comes from, and how to choose which may be used.',
  alternates: { canonical: '/models' },
};

const SOURCES: readonly { term: string; detail: string }[] = [
  {
    term: 'OpenRouter',
    detail: 'What each model can do, how much text it takes and what it costs.',
  },
  {
    term: 'Public tests and papers',
    detail: 'How each model scored on work like yours. A model without a score gets an estimate.',
  },
  {
    term: 'Your own work',
    detail: 'Not used yet. Heimdall records how requests turn out, and will learn from that later.',
  },
];

export default function ModelsPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Know what your models can do.</PageTitle>
        <Lede>
          Heimdall compares about 300 models by what they can do, what they cost and how they scored
          in public tests. You choose which of them it may use.
        </Lede>
        <div className="mt-6">
          <Notice>These facts are a snapshot. They do not update themselves yet.</Notice>
        </div>
      </PageHero>

      <PageSection labelledBy="sources">
        <SectionTitle id="sources">A report card, with sources</SectionTitle>
        <dl className="max-w-[72ch] space-y-4">
          {SOURCES.map((source) => (
            <div key={source.term}>
              <dt className="font-semibold">{source.term}</dt>
              <dd className="text-muted">{source.detail}</dd>
            </div>
          ))}
        </dl>
      </PageSection>

      <PageSection labelledBy="catalog">
        <SectionTitle id="catalog">See which model answered</SectionTitle>
        <p className="max-w-[72ch]">
          Every request in your workspace&apos;s log shows the models considered and why one was
          chosen.
        </p>
        <Actions>
          <ButtonLink href="/workspaces">Open your workspace</ButtonLink>
          <Link href="/docs/concepts/routing">How a model is chosen</Link>
        </Actions>
      </PageSection>
    </SiteChrome>
  );
}
