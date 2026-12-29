import Link from 'next/link';
import { CreateKey } from '@/components/workspace/key-dialogs';
import { KeyBadge } from '@/components/workspace/key-badge';
import { LocalTime } from '@/components/workspace/local-time';
import { PageHead, Shell } from '@/components/workspace/shell';
import {
  agentAddress,
  api,
  type ConnectionTargetChoice,
  type Key,
  type KeyEvent,
} from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';
import { eventText, spending } from '@/lib/workspace-words';

export const metadata = { title: 'API keys', robots: { index: false } };

const HELP = [
  'A key lets one program use Heimdall. Make one for each program, so you can stop one without stopping the rest.',
  'You see a key once, when you make it. If you lose it, replace it.',
  'A key that reaches its limit stops working until the limit starts again.',
];

function Rows({ home, keys }: { home: string; keys: readonly Key[] }) {
  return (
    <ul className="hd-rows">
      {keys.map((key) => (
        <li key={key.id} className="hd-row">
          <span className="min-w-48 flex-1">
            <Link className="font-semibold" href={`${home}/keys/${encodeURIComponent(key.id)}`}>
              {key.name}
            </Link>
            <span className="hd-hint block">Ends in {key.ending}</span>
          </span>
          <span className="min-w-40 text-sm">
            {spending(key)}
            <span className="hd-hint block">
              {key.last_used_at ? (
                <>
                  Last used <LocalTime at={key.last_used_at} only="date" />
                </>
              ) : (
                'Never used'
              )}
            </span>
          </span>
          <KeyBadge current={key} />
        </li>
      ))}
    </ul>
  );
}

export default async function KeysPage({ params }: { params: Promise<{ workspaceId: string }> }) {
  const { workspaceId } = await params;
  const loaded = await load(workspaceId, '/keys');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
  const manages = workspace.role === 'owner' || workspace.role === 'admin';
  const [found, events, options] = await Promise.all([
    api<{ keys: readonly Key[] }>(`/v1${home}/keys`),
    manages ? api<{ events: readonly KeyEvent[] }>(`/v1${home}/key-events`) : null,
    api<{ available_connection_targets: readonly ConnectionTargetChoice[] }>(
      `/v1${home}/keys/options`,
    ),
  ]);
  if (!found.ok) return <Problem what="Keys" why={found} email={me.email} />;
  const keys = [...found.value.keys].reverse();
  const live = keys.filter((key) => key.status !== 'revoked');
  const gone = keys.filter((key) => key.status === 'revoked');
  // Always in the same place: if it moved when the first key appears, the new key would vanish.
  const create =
    workspace.status === 'active' ? (
      <CreateKey
        workspace={workspace.id}
        address={agentAddress()}
        targets={options.ok ? options.value.available_connection_targets : undefined}
      />
    ) : null;

  return (
    <Shell email={me.email} workspace={workspace} page="/keys">
      <PageHead title="API keys" action={create} help={HELP}>
        {manages
          ? 'Each program that uses Heimdall needs a key.'
          : 'Each program that uses Heimdall needs a key. You see the ones you made.'}
      </PageHead>
      {options.ok ? null : (
        <p role="alert" className="hd-error">
          The connection choices could not be loaded, so keys keep their saved connections. Reload
          the page to change them.
        </p>
      )}
      {live.length > 0 ? (
        <Rows home={home} keys={live} />
      ) : (
        <div className="hd-panel grid gap-2">
          <h2>No keys yet</h2>
          <p>Make one to connect your first agent. You can set how much it may spend.</p>
        </div>
      )}
      {gone.length > 0 ? (
        <details className="hd-more">
          <summary>Deleted keys ({gone.length})</summary>
          <Rows home={home} keys={gone} />
        </details>
      ) : null}
      {events?.ok && events.value.events.length > 0 ? (
        <details className="hd-more">
          <summary>Who changed what</summary>
          <ul className="m-0 list-none divide-y divide-border p-0">
            {events.value.events.map((event, at) => (
              <li key={at} className="m-0 flex flex-wrap justify-between gap-x-6 py-3 text-sm">
                <span>{eventText(event).replace(/ revoked “/, ' deleted “')}</span>
                <span className="hd-hint">
                  <LocalTime at={event.at} />
                </span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </Shell>
  );
}
