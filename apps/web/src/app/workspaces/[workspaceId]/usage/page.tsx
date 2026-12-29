import Link from 'next/link';
import { SwitchedHere } from '@/components/workspace/connection-used';
import { PageHead, Shell } from '@/components/workspace/shell';
import { UsageChart, UsageTotals } from '@/components/workspace/usage-chart';
import { api, type Key, type People, type Usage } from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';
import { count, dollars, USAGE_BY, USAGE_PERIODS, usageGroupName } from '@/lib/workspace-words';

export const metadata = { title: 'Usage', robots: { index: false } };

const HELP = [
  'A person’s usage is what was done with the keys they made.',
  '“Recognising tasks” is what Heimdall spends to see what kind of work a request is.',
  'If a real cost is not known yet, the most it could have been is counted.',
  'Days and hours are in UTC.',
];

/** What was spent over time, and by which model, key, person, kind of work or connection. */
export default async function UsagePage({
  params,
  searchParams,
}: {
  params: Promise<{ workspaceId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { workspaceId } = await params;
  const given = await searchParams;
  const loaded = await load(workspaceId, '/usage');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
  const one = (name: string) => (typeof given[name] === 'string' ? given[name] : '');
  const period = one('period') in USAGE_PERIODS ? one('period') : 'month';
  const by = one('by') in USAGE_BY ? one('by') : 'model';
  const [key, person] = [one('key'), one('person')];
  const query = new URLSearchParams({ period, by });
  if (key) query.set('key', key);
  if (person) query.set('person', person);
  const [found, keys, people] = await Promise.all([
    api<Usage>(`/v1${home}/usage?${query}`),
    api<{ keys: readonly Key[] }>(`/v1${home}/keys`),
    api<People>(`/v1${home}/members`),
  ]);
  if (!found.ok) return <Problem what="Usage" why={found} email={me.email} />;
  const usage = found.value;
  const selects = [
    { name: 'period', label: 'When', value: period, options: Object.entries(USAGE_PERIODS) },
    {
      name: 'by',
      label: 'Split by',
      value: by,
      options: Object.entries(USAGE_BY).map(([id, each]) => [id, each.name] as const),
    },
    {
      name: 'person',
      label: 'Person',
      value: person,
      options: [
        ['', 'Everyone'] as const,
        ...(people.ok ? people.value.members : []).map((each) => [each.id, each.email] as const),
      ],
    },
    {
      name: 'key',
      label: 'Key',
      value: key,
      options: [
        ['', 'Every key'] as const,
        ...(keys.ok ? keys.value.keys : []).map(
          (each) => [each.id, `${each.name} (${each.ending})`] as const,
        ),
      ],
    },
  ];
  /** The requests behind one row. The list cannot be narrowed to a kind of work or a connection. */
  function requests(id: string | null): string | null {
    if (!id || by === 'task' || by === 'connection' || id === 'task-reader') return null;
    const narrowed = new URLSearchParams(query);
    narrowed.delete('by');
    if (period === 'year') narrowed.delete('period');
    narrowed.set(by, id);
    return `${home}/logs?${narrowed}`;
  }
  const empty = usage.total.requests === 0 && Number(usage.total.cost) === 0;

  return (
    <Shell email={me.email} workspace={workspace} page="/usage">
      <PageHead title="Usage" help={HELP}>
        What was used, by whom, and what it cost.
      </PageHead>
      <form
        method="get"
        aria-label="Choose what to show"
        className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] items-end gap-3"
      >
        {selects.map((each) => (
          <div key={each.name} className="hd-field">
            <label htmlFor={`usage-${each.name}`}>{each.label}</label>
            <select
              id={`usage-${each.name}`}
              key={each.value}
              name={each.name}
              defaultValue={each.value}
            >
              {each.options.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </div>
        ))}
        <button type="submit" className="hd-btn min-h-11 justify-self-start">
          Show
        </button>
      </form>
      {empty ? (
        <div className="hd-panel grid justify-items-start gap-3">
          <h2>Nothing was used in this time</h2>
          <p>Choose a longer time, or connect an agent and send a request.</p>
          <Link className="hd-btn" href={`${home}/connect`}>
            Connect an agent
          </Link>
        </div>
      ) : (
        <>
          <UsageTotals usage={usage} />
          <UsageChart usage={usage} />
          <section aria-labelledby="split" className="grid gap-3">
            <h2 id="split">By {USAGE_BY[by]?.name.toLowerCase()}</h2>
            <div className="overflow-x-auto">
              <table className="hd-table" aria-labelledby="split">
                <thead>
                  <tr>
                    <th scope="col">{USAGE_BY[by]?.name}</th>
                    <th scope="col">Cost</th>
                    <th scope="col">Requests</th>
                    <th scope="col">Failed</th>
                    <th scope="col">Tokens in</th>
                    <th scope="col">Tokens out</th>
                  </tr>
                </thead>
                <tbody>
                  {usage.groups.map((each) => {
                    const name = usageGroupName(by, each);
                    const to = requests(each.id);
                    return (
                      <tr key={each.id ?? ''}>
                        <td className="[overflow-wrap:anywhere]">
                          {to ? <Link href={to}>{name}</Link> : name}
                          <SwitchedHere by={by} group={each} />
                        </td>
                        <td>{dollars(each.cost)}</td>
                        <td>{each.id === 'task-reader' ? '—' : count(each.requests)}</td>
                        <td>{each.id === 'task-reader' ? '—' : count(each.failed)}</td>
                        <td>{count(each.input_tokens)}</td>
                        <td>{count(each.output_tokens)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {usage.groups_left_out ? (
              <p className="hd-hint">
                {count(usage.groups_left_out)} more with lower costs are not shown.
              </p>
            ) : null}
          </section>
        </>
      )}
    </Shell>
  );
}
