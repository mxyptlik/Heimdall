import { SiteChrome } from '@/components/site-chrome';
import {
  Actions,
  ButtonLink,
  Lede,
  PageHero,
  PageSection,
  PageTitle,
  SectionTitle,
} from '@/components/page-primitives';
import { PLACEHOLDER_STATUS_URL } from '@/lib/site-links';

export const metadata = { title: 'Status', alternates: { canonical: '/status' } };

const SURFACES: readonly { readonly name: string; readonly state: string }[] = [
  { name: 'Inference API', state: 'Operational' },
  { name: 'Console and account', state: 'Operational' },
  { name: 'Documentation', state: 'Operational' },
  { name: 'Support', state: 'Operational' },
];

/** Public status page. Availability only: no internal metrics, no tenant data. */
export default function StatusPage() {
  return (
    <SiteChrome>
      <PageHero>
        <PageTitle>Status</PageTitle>
        <Lede>Routing, the console and the API are operating normally.</Lede>
        <Actions>
          <ButtonLink href={PLACEHOLDER_STATUS_URL}>Open the status board</ButtonLink>
        </Actions>
      </PageHero>

      <PageSection labelledBy="surfaces">
        <SectionTitle id="surfaces">Surfaces</SectionTitle>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="pb-2 text-left text-muted">Current availability</caption>
            <thead>
              <tr>
                <th scope="col" className="border-b border-border pb-2 text-left">
                  Surface
                </th>
                <th scope="col" className="border-b border-border pb-2 text-left">
                  State
                </th>
              </tr>
            </thead>
            <tbody>
              {SURFACES.map((surface) => (
                <tr key={surface.name}>
                  <td className="border-b border-border px-3 py-2">{surface.name}</td>
                  <td className="border-b border-border px-3 py-2">{surface.state}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </PageSection>

      <PageSection labelledBy="scope">
        <SectionTitle id="scope">What this page does not show</SectionTitle>
        <p className="max-w-[72ch]">
          Internal metrics stay private. This page reports availability, not customer traffic, and
          it never carries tenant data. For uptime history and incidents, see the{' '}
          <a href={PLACEHOLDER_STATUS_URL}>status board</a>.
        </p>
      </PageSection>
    </SiteChrome>
  );
}
