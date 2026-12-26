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

export const metadata = {
  title: 'Product',
  description:
    'What Heimdall does between your agent and the models, step by step, and what stays with your application.',
  alternates: { canonical: '/product' },
};

const RESPONSIBILITIES: readonly { concern: string; app: string; heimdall: string }[] = [
  {
    concern: 'Conversation history',
    app: 'Owns it',
    heimdall: 'Sees the messages in each request, and passes them on',
  },
  { concern: 'Tool execution', app: 'Executes tools', heimdall: 'Never runs them' },
  {
    concern: 'Model choice',
    app: 'Sets the rules',
    heimdall: 'Chooses, and records why',
  },
  {
    concern: 'Provider credentials',
    app: 'Never sees them',
    heimdall: 'Uses your connected accounts, or the server owner’s OpenRouter key if you have none',
  },
  {
    concern: 'Spend authority',
    app: 'Sets a limit for each key',
    heimdall: 'Refuses a call before it can pass a cap',
  },
];

/** Product page: what it does, who does what, and how the decision is made. */
export default function ProductPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>The right model, without the guesswork.</PageTitle>
        <Lede>
          Heimdall sits between your agent and the models. It picks the best value model for the
          work, inside your rules, and tells you why.
        </Lede>
        <div className="mt-6">
          <Notice role="note">
            An early version. It has not yet been shown to save money on real work.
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
        <SectionTitle id="scene-heading">A request, step by step</SectionTitle>
        <p className="mb-6 max-w-[72ch]">
          Press a button to see each step. The same steps are written out below.
        </p>
        <RoutingSceneBoundary />
      </PageSection>

      <RoutingStory compact />

      <PageSection labelledBy="responsibilities">
        <SectionTitle id="responsibilities">Who does what</SectionTitle>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="pb-2 text-left text-muted">
              What your application does, and what Heimdall does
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

      <PageSection labelledBy="rules">
        <SectionTitle id="rules">Set the rules. Control the spend.</SectionTitle>
        <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
          <li>Choose which models may be used, and which never.</li>
          <li>Connect your own provider accounts, and choose which may be used.</li>
          <li>Aim for best, balanced or cheapest.</li>
          <li>Give each key its own limit, models and expiry.</li>
          <li>A call that could pass a spending cap is refused before it is sent.</li>
        </ul>
      </PageSection>

      <PageSection labelledBy="next">
        <SectionTitle id="next">Next</SectionTitle>
        <p>
          <Link href="/setup">Set up your first request</Link>, read{' '}
          <Link href="/docs/concepts/routing">how a model is chosen</Link>, or see{' '}
          <Link href="/trust">what is stored about you</Link>.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
