import Link from 'next/link';
import { redirect } from 'next/navigation';
import { WorkspaceProblem } from '@/components/workspace-problem';
import { WorkspaceShell } from '@/components/workspace-shell';
import { api, dollars, words, type Me, type Receipt } from '@/lib/workspace-api';

export const metadata = { title: 'Request', robots: { index: false } };

const clock = (when: string | null) => (when ? when.slice(0, 19).replace('T', ' ') : '—');

/** One request in full: each model tried, and everything that went into the choice. */
export default async function RequestPage({
  params,
}: {
  params: Promise<{ workspaceId: string; requestId: string }>;
}) {
  const { workspaceId, requestId } = await params;
  const home = `/workspaces/${encodeURIComponent(workspaceId)}`;
  const [me, found] = await Promise.all([
    api<Me>('/auth/me'),
    api<Receipt>(`/v1${home}/requests/${encodeURIComponent(requestId)}`),
  ]);
  if (!me.ok && me.status === 401) redirect('/workspaces');
  if (!me.ok) return <WorkspaceProblem what="Request" problem={me} />;
  if (!found.ok) {
    return <WorkspaceProblem what="Request" problem={found} email={me.value.email} />;
  }
  const request = found.value;
  const reason = request.decision?.['reason'];

  return (
    <WorkspaceShell email={me.value.email}>
      <p>
        <Link href={`${home}/logs`}>All requests</Link>
      </p>
      <h1>Request</h1>
      <dl>
        <dt>Number</dt>
        <dd>
          <code className="[overflow-wrap:anywhere]">{request.request_id}</code>
        </dd>
        <dt>Asked for</dt>
        <dd>{request.requested_model}</dd>
        <dt>Why this model</dt>
        <dd>{words(typeof reason === 'string' ? reason : null)}</dd>
        <dt>Result</dt>
        <dd>
          {request.state}
          {request.error ? `: ${words(request.error).toLowerCase()}` : ''}
        </dd>
        <dt>How it turned out</dt>
        <dd>{words(request.result)}</dd>
        <dt>Started and finished (UTC)</dt>
        <dd>
          {clock(request.created_at)} to {clock(request.finished_at)}
        </dd>
        <dt>Cost</dt>
        <dd>{request.cost === null ? 'Not known yet' : dollars(request.cost)}</dd>
      </dl>
      <h2>Models tried</h2>
      <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="Models tried table">
        <table aria-label="Models tried">
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">State</th>
              <th scope="col">Tokens in / out</th>
              <th scope="col">Read from cache</th>
              <th scope="col">Set aside</th>
              <th scope="col">Cost</th>
            </tr>
          </thead>
          <tbody>
            {request.attempts.map((each, at) => (
              <tr key={at}>
                <td>{each.served_model ?? each.model}</td>
                <td>{each.state}</td>
                <td>
                  {each.input_tokens ?? '—'} / {each.output_tokens ?? '—'}
                </td>
                <td>{each.cache_read_tokens ?? '—'}</td>
                <td>{dollars(each.held)}</td>
                <td>{each.cost === null ? 'Not known yet' : dollars(each.cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details>
        <summary>Everything that went into the choice</summary>
        <pre className="overflow-x-auto" tabIndex={0}>
          {JSON.stringify(request.decision, null, 2)}
        </pre>
      </details>
    </WorkspaceShell>
  );
}
