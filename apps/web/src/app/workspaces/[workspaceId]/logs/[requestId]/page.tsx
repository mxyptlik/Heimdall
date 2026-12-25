import Link from 'next/link';
import { ConnectionUsed } from '@/components/workspace/connection-used';
import { CopyButton } from '@/components/copy-button';
import { LocalTime } from '@/components/workspace/local-time';
import { StateBadge } from '@/components/workspace/request-rows';
import { PageHead, Shell } from '@/components/workspace/shell';
import { api, getConnections, type Receipt } from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';
import { dollars, errorText, reasonText, words } from '@/lib/workspace-words';

export const metadata = { title: 'Request', robots: { index: false } };

const TURNED_OUT: Record<string, string> = {
  worked: 'It was reported to work.',
  failed: 'It was reported not to work.',
  redone: 'It seems the work had to be redone.',
};
const count = (tokens: number | null) => (tokens === null ? '—' : tokens.toLocaleString('en'));

/** One request: which model answered, why, and what it cost. */
export default async function RequestPage({
  params,
}: {
  params: Promise<{ workspaceId: string; requestId: string }>;
}) {
  const { workspaceId, requestId } = await params;
  const path = `/logs/${encodeURIComponent(requestId)}`;
  const loaded = await load(workspaceId, path);
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
  const found = await api<Receipt>(`/v1${home}/requests/${encodeURIComponent(requestId)}`);
  if (!found.ok) return <Problem what="Request" why={found} email={me.email} />;
  const request = found.value;
  // Only for the connections' names. The receipt still shows the provider without them.
  const connections = await getConnections(workspace.id);
  const last = request.attempts.at(-1);
  const missed = request.attempts.slice(0, -1).map((each) => each.model);
  const reason = reasonText(request.decision?.['reason']);
  const task = request.decision?.['task'];
  const seconds = request.finished_at
    ? (Date.parse(request.finished_at) - Date.parse(request.created_at)) / 1000
    : null;
  const error = errorText(request.error);
  const outcome = TURNED_OUT[request.result];

  return (
    <Shell email={me.email} workspace={workspace} page="/logs">
      <p>
        <Link href={`${home}/logs`}>All requests</Link>
      </p>
      <PageHead
        title={
          <span className="flex flex-wrap items-center gap-3 [overflow-wrap:anywhere]">
            {last?.model ?? 'No model was used'} <StateBadge state={request.state} />
          </span>
        }
      >
        <LocalTime at={request.created_at} />
      </PageHead>
      {error ? <p className="hd-error">{error}</p> : null}
      {reason || missed.length > 0 || outcome ? (
        <section aria-labelledby="why" className="grid gap-2">
          <h2 id="why">Why this model?</h2>
          {reason ? <p>{reason}</p> : null}
          {missed.length > 0 ? <p>Tried first, without an answer: {missed.join(', ')}.</p> : null}
          {outcome ? <p>{outcome}</p> : null}
        </section>
      ) : null}
      <ConnectionUsed
        attempts={request.attempts}
        succeeded={request.state === 'succeeded'}
        known={connections.ok ? connections.value : null}
      />
      <dl className="hd-facts hd-panel">
        <div>
          <dt>Cost</dt>
          <dd>{request.cost === null ? 'Not known yet' : dollars(request.cost)}</dd>
        </div>
        <div>
          <dt>Time taken</dt>
          <dd>
            {seconds === null
              ? '—'
              : seconds < 1
                ? 'Under a second'
                : `${seconds.toFixed(1)} seconds`}
          </dd>
        </div>
        <div>
          <dt>Kind of work</dt>
          <dd>{typeof task === 'string' ? words(task) : 'Not known'}</dd>
        </div>
        <div>
          <dt>Tokens sent and received</dt>
          <dd>
            {count(last?.input_tokens ?? null)} and {count(last?.output_tokens ?? null)}
          </dd>
        </div>
        <div>
          <dt>Your program asked for</dt>
          <dd className="[overflow-wrap:anywhere]">{request.requested_model}</dd>
        </div>
      </dl>
      <p className="hd-hint">
        Need help with this one? Quote its number: <code>{request.request_id}</code>{' '}
        <CopyButton text={request.request_id} label="Copy" />
      </p>
    </Shell>
  );
}
