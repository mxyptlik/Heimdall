import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';
import { RoutingStory } from '@/components/routing-story';
import { RoutingSceneBoundary } from '@/components/routing-scene-boundary';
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

export const metadata = { title: 'Product', alternates: { canonical: '/product' } };

const RESPONSIBILITIES: readonly { concern: string; app: string; heimdall: string }[] = [
  {
    concern: 'Conversation history',
    app: 'Owns it',
    heimdall: 'Receives the messages for the request only',
  },
  { concern: 'Tool execution', app: 'Executes tools', heimdall: 'Selects which tools to expose' },
  {
    concern: 'Model choice',
    app: 'States the workload and policy',
    heimdall: 'Selects and records the candidate',
  },
  {
    concern: 'Provider credentials',
    app: 'Supplies its own (BYOK)',
    heimdall: 'Stores wrapped, never returns',
  },
  {
    concern: 'Spend authority',
    app: 'Sets limits in policy',
    heimdall: 'Enforces them before dispatch',
  },
];

/** Product page: what it does, who does what, and how the decision is made. */
export default function ProductPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>More capable routing. Less guesswork.</PageTitle>
        <Lede>
          A routing gateway between your application and model providers. It decides which model to
          use and which tools to expose, under a policy you control, and returns the decision with
          its reasons.
        </Lede>
        <div className="mt-6">
          <Notice role="note">
            Bring your own provider keys. Live routing activates as soon as a connection and a
            published policy exist.
          </Notice>
        </div>
        <Actions>
          <ButtonLink href="/setup">Set up your first request</ButtonLink>
          <ButtonLink href="/docs/concepts/routing" variant="secondary">
            How routing works
          </ButtonLink>
        </Actions>
      </PageHero>

      <PageSection labelledBy="scene-heading">
        <SectionTitle id="scene-heading">The routing path, stage by stage</SectionTitle>
        <p className="mb-6 max-w-[72ch]">
          Walk the five stages of a request. Each button moves the demonstration; the prose below
          describes the same path in words.
        </p>
        <RoutingSceneBoundary />
      </PageSection>

      <RoutingStory compact />

      <PageSection labelledBy="responsibilities">
        <SectionTitle id="responsibilities">Who does what</SectionTitle>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="pb-2 text-left text-muted">
              Responsibility split between your application and Heimdall
            </caption>
            <thead>
              <tr>
                <th scope="col" className="border-b border-border pb-2 text-left">
                  Concern
                </th>
                <th scope="col" className="border-b border-border pb-2 text-left">
                  Your application
                </th>
                <th scope="col" className="border-b border-border pb-2 text-left">
                  Heimdall
                </th>
              </tr>
            </thead>
            <tbody>
              {RESPONSIBILITIES.map((row) => (
                <tr key={row.concern}>
                  <th
                    scope="row"
                    className="border-b border-border px-3 py-2 text-left font-semibold"
                  >
                    {row.concern}
                  </th>
                  <td className="border-b border-border px-3 py-2">{row.app}</td>
                  <td className="border-b border-border px-3 py-2">{row.heimdall}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </PageSection>

      <PageSection labelledBy="policy">
        <SectionTitle id="policy">Set the standard. Control the spend.</SectionTitle>
        <p className="max-w-[72ch]">
          A platform baseline sets the outer bounds. A workspace policy can only <em>narrow</em> it
          — a tighter quality floor, a smaller budget, fewer egress regions. An attempt to widen it
          is refused with a reason rather than silently accepted.
        </p>
        <ul className="mt-4 max-w-[72ch] list-disc space-y-2 pl-6">
          <li>Quality: a floor the candidate must meet, checked against measured evidence.</li>
          <li>Latency and reliability: ceilings and minimums the candidate must satisfy.</li>
          <li>Egress: which regions and providers may see the request.</li>
          <li>Budget: a hard cap enforced before dispatch, not after the fact.</li>
        </ul>
      </PageSection>

      <PageSection labelledBy="evidence">
        <SectionTitle id="evidence">Evidence, not invented scores</SectionTitle>
        <p className="max-w-[72ch]">
          Every model field carries provenance. A declared value from a provider catalog is labelled
          declared; a measured value comes from a held-out evaluation with a recorded sample size; a
          fixture is labelled as a fixture. Unknown stays unknown — it never defaults to zero, and a
          capability is never inferred from a model name.
        </p>
      </PageSection>

      <PageSection labelledBy="next">
        <SectionTitle id="next">Next</SectionTitle>
        <p>
          <Link href="/setup">Set up your first request</Link>, read the{' '}
          <Link href="/docs/concepts/routing">routing concept</Link>, or see the{' '}
          <Link href="/trust">trust page</Link> for the full data-boundary statement.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
