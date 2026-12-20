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

export const metadata = { title: 'Models', alternates: { canonical: '/models' } };

const SOURCES: readonly { term: string; detail: string }[] = [
  {
    term: 'Provider catalog and documentation',
    detail:
      'Model identity, declared capability, context limits and published prices. A declaration is not a measured quality result.',
  },
  {
    term: 'Held-out evaluations',
    detail:
      'Workload-specific quality, latency and reliability, when a reviewed evaluation has been run.',
  },
  {
    term: 'Supporting benchmarks',
    detail:
      'Additional context with provenance and licensing constraints. A public benchmark alone does not make a model eligible.',
  },
  {
    term: 'Freshness and uncertainty',
    detail:
      'Source revisions and evidence age help explain a decision. Missing prices and measurements stay unknown.',
  },
];

export default function ModelsPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Know what your models can do.</PageTitle>
        <Lede>
          Model profiles give routing a factual foundation: supported inputs, context capacity, tool
          support, prices and measured performance. Your workspace catalog shows the evidence
          available to your policy, with missing information marked as unknown.
        </Lede>
        <div className="mt-6">
          <Notice>
            Your workspace catalog reflects your connected providers and reviewed evidence. Sign in
            to see the profiles your policy can reach.
          </Notice>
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
        <SectionTitle id="catalog">Explore the catalog your application actually uses</SectionTitle>
        <p className="max-w-[72ch]">
          This page never exposes a tenant catalog or presents a fixture profile as a live model.
          Sign in to inspect your workspace&apos;s available profiles and routing constraints.
        </p>
        <Actions>
          <ButtonLink href="/console/models">Open workspace models</ButtonLink>
          <Link href="/docs/concepts/routing">How profiles inform routing</Link>
        </Actions>
      </PageSection>
    </SiteChrome>
  );
}
