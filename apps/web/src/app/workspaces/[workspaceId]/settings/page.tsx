import Link from 'next/link';
import { DeleteWorkspace } from '@/components/workspace/delete-dialogs';
import { OwnKeyLimit, Rename } from '@/components/workspace/people-dialogs';
import { PageHead, Shell } from '@/components/workspace/shell';
import { load } from '@/lib/workspace-page';
import { count, dollars } from '@/lib/workspace-words';

export const metadata = { title: 'Settings', robots: { index: false } };

type Params = { params: Promise<{ workspaceId: string }> };

export default async function SettingsPage({ params }: Params) {
  const { workspaceId } = await params;
  const loaded = await load(workspaceId, '/settings');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const manages = workspace.role === 'owner' || workspace.role === 'admin';
  return (
    <Shell email={me.email} workspace={workspace} page="/settings">
      <PageHead
        title="Settings"
        action={manages ? <Rename workspace={workspace.id} name={workspace.name} /> : null}
      />
      <section aria-labelledby="limits" className="grid gap-3">
        <h2 id="limits">Limits</h2>
        <dl className="hd-facts hd-panel">
          <div>
            <dt>Most it can spend</dt>
            <dd>{dollars(workspace.cap)}</dd>
          </div>
          <div>
            <dt>Requests a minute</dt>
            <dd>{count(workspace.requests_per_minute)}</dd>
          </div>
          <div>
            <dt>Requests at the same time</dt>
            <dd>{count(workspace.concurrent_requests)}</dd>
          </div>
        </dl>
        <p className="hd-hint">
          The person who runs this server sets these. You can set lower limits on{' '}
          <Link href={`/workspaces/${encodeURIComponent(workspace.id)}/keys`}>each key</Link>.
        </p>
      </section>
      {workspace.own_key ? (
        <section aria-labelledby="own-keys" className="grid justify-items-start gap-3">
          <h2 id="own-keys">Your own provider keys</h2>
          <p>
            {workspace.own_key.limit === null
              ? 'No limit is set.'
              : `Limit: ${dollars(workspace.own_key.limit)} in all.`}{' '}
            Calls that a flat-fee plan covers are not counted.
          </p>
          {manages ? (
            <OwnKeyLimit workspace={workspace.id} limit={workspace.own_key.limit} />
          ) : null}
        </section>
      ) : null}
      <section aria-labelledby="delete" className="grid justify-items-start gap-3">
        <h2 id="delete">Delete this workspace</h2>
        {workspace.role === 'owner' ? (
          <>
            <p>Its keys stop working and its list of requests is erased. It cannot be undone.</p>
            <DeleteWorkspace workspace={workspace.id} name={workspace.name} />
          </>
        ) : (
          <p>Only an owner can do this.</p>
        )}
      </section>
    </Shell>
  );
}
