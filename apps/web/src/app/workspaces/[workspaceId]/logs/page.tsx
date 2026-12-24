import Link from 'next/link';
import { redirect } from 'next/navigation';
import { WorkspaceProblem } from '@/components/workspace-problem';
import { WorkspaceShell } from '@/components/workspace-shell';
import {
  api,
  dollars,
  REQUEST_STATES,
  words,
  type Key,
  type LoggedRequest,
  type Me,
} from '@/lib/workspace-api';

export const metadata = { title: 'Requests', robots: { index: false } };

const FILTERS = ['key', 'state', 'model', 'before'] as const;

/** Every request in the workspace: who asked, which model answered, why, and what it cost. */
export default async function LogsPage({
  params,
  searchParams,
}: {
  params: Promise<{ workspaceId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { workspaceId } = await params;
  const given = await searchParams;
  const home = `/workspaces/${encodeURIComponent(workspaceId)}`;
  const query = new URLSearchParams();
  for (const name of FILTERS) {
    const value = given[name];
    if (typeof value === 'string' && value.trim()) query.set(name, value.trim());
  }
  const [me, found, keys] = await Promise.all([
    api<Me>('/auth/me'),
    api<{ requests: readonly LoggedRequest[]; next: string | null }>(
      `/v1${home}/requests?${query}`,
    ),
    api<{ keys: readonly Key[] }>(`/v1${home}/keys`),
  ]);
  if (!me.ok && me.status === 401) redirect('/workspaces');
  if (!me.ok) return <WorkspaceProblem what="Workspace" problem={me} />;
  if (!found.ok) {
    return <WorkspaceProblem what="Workspace" problem={found} email={me.value.email} />;
  }
  const { requests, next } = found.value;
  const older = new URLSearchParams(query);
  if (next) older.set('before', next);
  const newest = new URLSearchParams(query);
  newest.delete('before');

  return (
    <WorkspaceShell email={me.value.email}>
      <p>
        <Link href={home}>Back to the workspace</Link>
      </p>
      <h1>Requests</h1>
      <p>
        What was asked and answered is never kept here. Requests refused before any model was
        chosen, such as those over a limit, are not listed.
      </p>
      <form method="get" className="heimdall-inline-form" aria-label="Filter requests">
        {keys.ok ? (
          <div className="heimdall-field">
            <label htmlFor="log-key">Key</label>
            <select id="log-key" name="key" defaultValue={query.get('key') ?? ''}>
              <option value="">All keys</option>
              {keys.value.keys.map((key) => (
                <option key={key.id} value={key.id}>
                  {key.name} ({key.ending})
                </option>
              ))}
            </select>
          </div>
        ) : null}
        <div className="heimdall-field">
          <label htmlFor="log-state">Result</label>
          <select id="log-state" name="state" defaultValue={query.get('state') ?? ''}>
            <option value="">All results</option>
            {REQUEST_STATES.map((state) => (
              <option key={state}>{state}</option>
            ))}
          </select>
        </div>
        <div className="heimdall-field">
          <label htmlFor="log-model">Model</label>
          <input id="log-model" name="model" defaultValue={query.get('model') ?? ''} />
        </div>
        <button type="submit">Show</button>
      </form>
      {requests.length === 0 ? (
        <p>No requests match.</p>
      ) : (
        <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="Requests table">
          <table aria-label="Requests">
            <thead>
              <tr>
                <th scope="col">Time (UTC)</th>
                <th scope="col">Key</th>
                <th scope="col">Model</th>
                <th scope="col">Kind of work</th>
                <th scope="col">Why this model</th>
                <th scope="col">Result</th>
                <th scope="col">Tokens in / out</th>
                <th scope="col">Seconds</th>
                <th scope="col">Cost</th>
              </tr>
            </thead>
            <tbody>
              {requests.map((each) => (
                <tr key={each.request_id}>
                  <td>
                    <Link href={`${home}/logs/${encodeURIComponent(each.request_id)}`}>
                      {each.created_at.slice(0, 19).replace('T', ' ')}
                    </Link>
                  </td>
                  <td>{each.key ? each.key.name : '—'}</td>
                  <td>
                    {each.model ?? '—'}
                    {each.tries > 1 ? ` (try ${each.tries})` : ''}
                  </td>
                  <td>{words(each.task)}</td>
                  <td>{words(each.reason)}</td>
                  <td>
                    {each.state}
                    {each.error ? `: ${words(each.error).toLowerCase()}` : ''}
                  </td>
                  <td>
                    {each.input_tokens ?? '—'} / {each.output_tokens ?? '—'}
                  </td>
                  <td>{each.seconds ?? '—'}</td>
                  <td>{each.cost === null ? 'Not known yet' : dollars(each.cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p>
        {query.has('before') ? <Link href={`${home}/logs?${newest}`}>Newest</Link> : null}{' '}
        {next ? <Link href={`${home}/logs?${older}`}>Older</Link> : null}
      </p>
    </WorkspaceShell>
  );
}
