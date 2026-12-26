import { SiteChrome } from '@/components/site-chrome';
import { Lede, PageHero, PageSection, PageTitle, SectionTitle } from '@/components/page-primitives';
import { REPO_URL } from '@/lib/site-links';

export const metadata = {
  title: 'Changelog',
  description: 'What changed in Heimdall, and when.',
  alternates: { canonical: '/changelog' },
};

const CHANGES: readonly { readonly date: string; readonly items: readonly string[] }[] = [
  {
    date: '2026-12-26',
    items: [
      'A workspace can connect its own provider accounts, put them in order, and choose which may be used.',
      'An evidence report shows how requests turned out, by kind of work and model.',
      'A second model can judge a sample of finished answers, if the server and the workspace turn it on. It changes no pick.',
    ],
  },
  {
    date: '2026-12-24',
    items: [
      'A Usage page shows what was spent over time, by model, key, person and kind of work. The list of requests can be saved as a spreadsheet.',
      'You can delete your account, and an owner can delete a workspace.',
      'You pick models from a searchable list of everything Heimdall supports, not by typing names.',
      'Keys, invitations and roles are changed in small windows. Each workspace has separate pages, with help you can open.',
      'People can sign up on their own, if whoever runs the server allows it. An unused sign-in ends after two hours.',
      'Heimdall chooses the best value model for each kind of work, and keeps a conversation on it.',
      'A workspace can pick its models, block others, and refuse companies that train on prompts.',
      'Each API key has its own spending limit, models, expiry and permissions, and can be paused or replaced.',
      'A log of requests shows which key asked, which model answered, why, and the cost.',
      'The first version, written in TypeScript, was removed.',
    ],
  },
  {
    date: '2026-12-23',
    items: [
      'Any agent that speaks the OpenAI or Anthropic formats can connect, with images and files.',
      'Models are ranked for 36 kinds of work, using public tests.',
    ],
  },
  {
    date: '2026-12-22',
    items: ['Work began on the Python server, with spending caps, streaming and safe retries.'],
  },
];

export default function ChangelogPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Changelog</PageTitle>
        <Lede>
          What changed, and when. There are no numbered versions yet. Every change is in the{' '}
          <a href={`${REPO_URL}/commits/master`}>source code history</a>.
        </Lede>
      </PageHero>

      {CHANGES.map((change) => (
        <PageSection key={change.date} labelledBy={`on-${change.date}`}>
          <SectionTitle id={`on-${change.date}`}>{change.date}</SectionTitle>
          <ul className="max-w-[72ch] list-disc space-y-2 pl-6">
            {change.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </PageSection>
      ))}
    </SiteChrome>
  );
}
