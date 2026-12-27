import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { ModelList } from '@/components/workspace/model-list';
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
    'Search the AI models Heimdall can use, with what each one can do and what it costs.',
  alternates: { canonical: '/models' },
};

const SOURCES: readonly { term: string; detail: string }[] = [
  {
    term: 'OpenRouter',
    detail: 'What each model can do, how much text it takes and what it costs.',
  },
  {
    term: 'Your connected providers',
    detail: 'Which models your own accounts offer, and at what price where the provider says.',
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
          <Notice>
            The facts and scores here are a snapshot. Only newly sold models are added by
            themselves.
          </Notice>
        </div>
      </PageHero>

      <PageSection labelledBy="supported">
        <SectionTitle id="supported">Every model Heimdall supports</SectionTitle>
        <div className="max-w-[72ch]">
          <ModelList tall />
        </div>
      </PageSection>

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
          Your workspace lists every request, with the model that answered, why it was chosen and
          what it cost.
        </p>
        <Actions>
          <ButtonLink href="/workspaces">Open your workspace</ButtonLink>
          <Link href="/docs/concepts/routing">How a model is chosen</Link>
        </Actions>
      </PageSection>
    </SiteChrome>
  );
}
