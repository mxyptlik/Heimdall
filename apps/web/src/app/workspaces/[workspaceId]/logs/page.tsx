import Link from 'next/link';
import { RequestRows } from '@/components/workspace/request-rows';
import { PageHead, Shell } from '@/components/workspace/shell';
import {
  api,
  REQUEST_STATES,
  type Key,
  type LoggedRequest,
  type People,
} from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';
import { STATE_TEXT } from '@/lib/workspace-words';

export const metadata = { title: 'Requests', robots: { index: false } };

const FILTERS = ['key', 'person', 'state', 'model', 'period', 'before'] as const;
const HOUR = 3_600_000;
const PERIODS: Record<string, { name: string; hours: number }> = {
  hour: { name: 'Last hour', hours: 1 },
  day: { name: 'Last 24 hours', hours: 24 },
  week: { name: 'Last 7 days', hours: 24 * 7 },
  month: { name: 'Last 30 days', hours: 24 * 30 },
};
const HELP = [
  'Open a request to see why that model was chosen.',
  'What was asked and answered is never shown here.',
  'The spreadsheet holds up to the latest 10,000 requests that match.',
  'Requests that were turned away before a model was chosen, such as those over a limit, are not listed.',
];

/** Every request in the workspace: which model answered, and what it cost. */
export default async function LogsPage({
  params,
  searchParams,
}: {
  params: Promise<{ workspaceId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { workspaceId } = await params;
  const given = await searchParams;
  const loaded = await load(workspaceId, '/logs');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
  const query = new URLSearchParams();
  for (const name of FILTERS) {
    const value = given[name];
    if (typeof value === 'string' && value.trim()) query.set(name, value.trim());
  }
  const asked = new URLSearchParams(query);
  asked.delete('period');
  const period = PERIODS[query.get('period') ?? ''];
  if (period) asked.set('since', new Date(Date.now() - period.hours * HOUR).toISOString());
  const [found, keys, used, people] = await Promise.all([
    api<{ requests: readonly LoggedRequest[]; next: string | null }>(
      `/v1${home}/requests?${asked}`,
    ),
    api<{ keys: readonly Key[] }>(`/v1${home}/keys`),
    api<{ models: readonly string[] }>(`/v1${home}/requests/models`),
    api<People>(`/v1${home}/members`),
  ]);
  if (!found.ok) return <Problem what="Requests" why={found} email={me.email} />;
  const { requests, next } = found.value;
  const older = new URLSearchParams(query);
  if (next) older.set('before', next);
  const newest = new URLSearchParams(query);
  newest.delete('before');
  const filtered = query.size > 0;
  const file = new URLSearchParams(asked);
  file.delete('before');
  const selects = [
    {
      name: 'period',
      label: 'When',
      any: 'Any time',
      options: Object.entries(PERIODS).map(([value, each]) => [value, each.name] as const),
    },
    {
      name: 'model',
      label: 'Model',
      any: 'Every model',
      options: (used.ok ? used.value.models : []).map((id) => [id, id] as const),
    },
    {
      name: 'key',
      label: 'Key',
      any: 'Every key',
      options: (keys.ok ? keys.value.keys : []).map(
        (key) => [key.id, `${key.name} (${key.ending})`] as const,
      ),
    },
    {
      name: 'person',
      label: 'Person',
      any: 'Everyone',
      options: (people.ok ? people.value.members : []).map(
        (each) => [each.id, each.email] as const,
      ),
    },
    {
      name: 'state',
      label: 'Result',
      any: 'Every result',
      options: REQUEST_STATES.map((state) => [state, STATE_TEXT[state]] as const),
    },
  ];

  return (
    <Shell email={me.email} workspace={workspace} page="/logs">
      <PageHead title="Requests" help={HELP}>
        Which model answered, and what it cost.
      </PageHead>
      {requests.length === 0 && !filtered ? (
        <div className="hd-panel grid justify-items-start gap-3">
          <h2>No requests yet</h2>
          <p>They show up here once your agent is connected.</p>
          <Link className="hd-btn hd-btn--main" href={`${home}/connect`}>
            Connect an agent
          </Link>
        </div>
      ) : (
        <>
          <form
            method="get"
            aria-label="Filter requests"
            className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] items-end gap-3"
          >
            {selects.map((each) => (
              <div key={each.name} className="hd-field">
                <label htmlFor={`log-${each.name}`}>{each.label}</label>
                <select
                  id={`log-${each.name}`}
                  key={query.get(each.name) ?? ''}
                  name={each.name}
                  defaultValue={query.get(each.name) ?? ''}
                >
                  <option value="">{each.any}</option>
                  {each.options.map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </select>
              </div>
            ))}
            <div className="flex items-center gap-4">
              <button type="submit" className="hd-btn min-h-11">
                Show
              </button>
              {filtered ? <Link href={`${home}/logs`}>Clear</Link> : null}
            </div>
          </form>
          {requests.length === 0 ? (
            <p>No requests match. Try a longer time, or clear the filters.</p>
          ) : (
            <RequestRows home={home} requests={requests} />
          )}
          <p className="flex flex-wrap gap-6">
            {query.has('before') ? (
              <Link href={`${home}/logs?${newest}`}>Back to newest</Link>
            ) : null}
            {next ? <Link href={`${home}/logs?${older}`}>Older requests</Link> : null}
            {requests.length ? (
              <a href={`/v1${home}/requests/csv?${file}`} download>
                Download as a spreadsheet (CSV)
              </a>
            ) : null}
          </p>
        </>
      )}
    </Shell>
  );
}
