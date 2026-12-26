import Link from 'next/link';
import { ActionButton } from '@/components/workspace/form-dialog';
import { KeyBadge } from '@/components/workspace/key-badge';
import { KeyActions } from '@/components/workspace/key-dialogs';
import { LocalTime } from '@/components/workspace/local-time';
import { PageHead, Shell } from '@/components/workspace/shell';
import { UsageChart, UsageTotals } from '@/components/workspace/usage-chart';
import { pauseKey } from '@/lib/workspace-actions';
import { connectionText } from '@/lib/connection-targets';
import { api, type ConnectionTargetChoice, type Key, type Usage } from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';
import { ACCESS_TEXT, goneFrom, spending } from '@/lib/workspace-words';

export const metadata = { title: 'API key', robots: { index: false } };

export default async function KeyPage({
  params,
}: {
  params: Promise<{ workspaceId: string; keyId: string }>;
}) {
  const { workspaceId, keyId } = await params;
  const loaded = await load(workspaceId, `/keys/${encodeURIComponent(keyId)}`);
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
  const id = encodeURIComponent(keyId);
  const [found, usage, options] = await Promise.all([
    api<{ keys: readonly Key[] }>(`/v1${home}/keys`),
    api<Usage>(`/v1${home}/usage?key=${id}`),
    api<{ available_connection_targets: readonly ConnectionTargetChoice[] }>(
      `/v1${home}/keys/options`,
    ),
  ]);
  const targets = options.ok ? options.value.available_connection_targets : undefined;
  if (!found.ok) return <Problem what="Key" why={found} email={me.email} />;
  const key = found.value.keys.find(({ id }) => id === keyId);
  if (!key) {
    const why = { status: 404, message: 'There is no such key, or someone else made it.' };
    return <Problem what="Key" why={why} email={me.email} />;
  }
  const paused = key.status === 'paused';
  // Only a key kept to a list can name a model that is not there now.
  const listed = key.models.length
    ? await api<{ leaf_ids: readonly string[] }>('/v1/catalog/tree')
    : null;
  const notPublic = listed?.ok ? goneFrom(key.models, listed.value.leaf_ids) : [];
  // One of those may be offered by this workspace's own connections. An older server cannot say.
  const own = notPublic.length
    ? await api<{ models: readonly { id: string }[] }>(`/v1${home}/models`)
    : null;
  const mine = new Set(own?.ok ? own.value.models.map((each) => each.id) : []);
  const gone = notPublic.filter((each) => !mine.has(each));

  return (
    <Shell email={me.email} workspace={workspace} page="/keys">
      <p>
        <Link href={`${home}/keys`}>All keys</Link>
      </p>
      <PageHead
        title={
          <span className="flex flex-wrap items-center gap-3 [overflow-wrap:anywhere]">
            {key.name} <KeyBadge current={key} />
          </span>
        }
      >
        Ends in {key.ending}
      </PageHead>
      {key.environment ? (
        <p className="hd-notice">
          This key is part of the server’s own settings, so it can only be changed there.
        </p>
      ) : key.status === 'revoked' ? null : (
        <div className="flex flex-wrap gap-3">
          <KeyActions workspace={workspace.id} current={key} gone={gone} targets={targets} />
          <ActionButton
            action={pauseKey}
            fields={{ workspace: workspace.id, key: key.id, paused: String(!paused) }}
          >
            {paused ? 'Start again' : 'Pause'}
          </ActionButton>
        </div>
      )}
      {options.ok ? null : (
        <p role="alert" className="hd-error">
          The connection choices could not be loaded, so keys keep their saved connections. Reload
          the page to change them.
        </p>
      )}
      <dl className="hd-facts hd-panel">
        <div>
          <dt>Spent</dt>
          <dd>{spending(key)}</dd>
        </div>
        <div>
          <dt>For</dt>
          <dd>{ACCESS_TEXT[key.access].name}</dd>
        </div>
        <div>
          <dt>Models</dt>
          <dd className="[overflow-wrap:anywhere]">
            {key.models.length
              ? key.models
                  .map((each) => (gone.includes(each) ? `${each} (Not available now)` : each))
                  .join(', ')
              : 'Any this workspace allows'}
          </dd>
        </div>
        <div>
          <dt>Connections</dt>
          <dd className="[overflow-wrap:anywhere]">
            {connectionText(
              key.connection_mode,
              key.connection_targets,
              targets ?? [],
              'Any this workspace allows',
            )}
          </dd>
        </div>
        <div>
          <dt>Requests a minute</dt>
          <dd>{key.requests_per_minute ?? 'Same as the workspace'}</dd>
        </div>
        <div>
          <dt>Stops working</dt>
          <dd>{key.expires_at ? <LocalTime at={key.expires_at} only="date" /> : 'Never'}</dd>
        </div>
        <div>
          <dt>Made</dt>
          <dd className="[overflow-wrap:anywhere]">
            <LocalTime at={key.created_at} only="date" />
            {key.created_by ? ` by ${key.created_by}` : ''}
          </dd>
        </div>
        {key.old_key_works_until ? (
          <div>
            <dt>The old key works until</dt>
            <dd>
              <LocalTime at={key.old_key_works_until} />
            </dd>
          </div>
        ) : null}
      </dl>
      <section aria-labelledby="used" className="grid gap-4">
        <h2 id="used">Usage in the last 30 days</h2>
        {!usage.ok ? (
          <p role="alert">{usage.message}</p>
        ) : usage.value.total.requests === 0 ? (
          <p>It was not used.</p>
        ) : (
          <>
            <UsageTotals usage={usage.value} />
            <UsageChart usage={usage.value} />
          </>
        )}
        <p className="flex flex-wrap gap-6">
          <Link href={`${home}/usage?key=${id}`}>See more of its usage</Link>
          <Link href={`${home}/logs?key=${id}`}>See its requests</Link>
        </p>
      </section>
    </Shell>
  );
}
