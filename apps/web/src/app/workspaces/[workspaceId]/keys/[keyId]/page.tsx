import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ActionForm } from '@/components/action-form';
import { KEY_ACCESS, KeyFields, spending } from '@/components/workspace-keys';
import { WorkspaceProblem } from '@/components/workspace-problem';
import { WorkspaceShell } from '@/components/workspace-shell';
import { changeKey, pauseKey, replaceKey, revokeKey } from '@/lib/workspace-actions';
import { api, day, type Key, type Me } from '@/lib/workspace-api';

export const metadata = { title: 'API key', robots: { index: false } };

export default async function KeyPage({
  params,
}: {
  params: Promise<{ workspaceId: string; keyId: string }>;
}) {
  const { workspaceId, keyId } = await params;
  const home = `/workspaces/${encodeURIComponent(workspaceId)}`;
  const [me, found] = await Promise.all([
    api<Me>('/auth/me'),
    api<{ keys: readonly Key[] }>(`/v1${home}/keys`),
  ]);
  if (!me.ok && me.status === 401) redirect('/workspaces');
  if (!me.ok) return <WorkspaceProblem what="Key" problem={me} />;
  if (!found.ok) return <WorkspaceProblem what="Key" problem={found} email={me.value.email} />;
  const key = found.value.keys.find(({ id }) => id === keyId);
  if (!key) {
    const problem = { status: 404, message: 'There is no such key, or someone else made it.' };
    return <WorkspaceProblem what="Key" problem={problem} email={me.value.email} />;
  }
  const fields = { workspace: workspaceId, key: key.id };
  const paused = key.status === 'paused';

  return (
    <WorkspaceShell email={me.value.email}>
      <p>
        <Link href={home}>Back to the workspace</Link>
      </p>
      <h1>{key.name}</h1>
      <dl>
        <dt>Status</dt>
        <dd>{key.status}</dd>
        <dt>Ends in</dt>
        <dd>
          <code>{key.ending}</code>
        </dd>
        <dt>Spent</dt>
        <dd>{spending(key)}</dd>
        <dt>Can</dt>
        <dd>{KEY_ACCESS[key.access]}</dd>
        <dt>Created</dt>
        <dd>
          {day(key.created_at)}
          {key.created_by ? ` by ${key.created_by}` : ''}
        </dd>
        <dt>Expires</dt>
        <dd>{day(key.expires_at)}</dd>
        {key.old_key_works_until ? (
          <>
            <dt>The key before it works until</dt>
            <dd>{key.old_key_works_until.slice(0, 16).replace('T', ' ')} UTC</dd>
          </>
        ) : null}
      </dl>
      <p>
        <Link href={`${home}/logs?key=${encodeURIComponent(key.id)}`}>
          See the requests it made
        </Link>
      </p>
      {key.environment ? (
        <p>This key is set in the server’s settings, so it can only be changed there.</p>
      ) : key.status === 'revoked' ? (
        <p>This key was revoked. Make a new one.</p>
      ) : (
        <>
          <section className="heimdall-card" aria-labelledby="change">
            <h2 id="change">Change it</h2>
            <ActionForm action={changeKey} fields={fields} submitLabel="Save">
              <KeyFields key={JSON.stringify(key)} current={key} />
            </ActionForm>
          </section>
          <section className="heimdall-card" aria-labelledby="stop">
            <h2 id="stop">Stop or replace it</h2>
            <ActionForm
              action={pauseKey}
              fields={{ ...fields, paused: String(!paused) }}
              submitLabel={paused ? 'Let it work again' : 'Pause'}
            />
            <ActionForm
              action={replaceKey}
              fields={fields}
              submitLabel="Replace"
              secretLabel="New API key:"
              confirmation="You get a new key with the same limits, good for 90 days."
            >
              <div className="heimdall-field">
                <label htmlFor="grace">The old key</label>
                <select id="grace" name="grace" defaultValue="24">
                  <option value="0">Stops now (it may have leaked)</option>
                  <option value="24">Works for one more day</option>
                  <option value="168">Works for one more week</option>
                </select>
              </div>
            </ActionForm>
            <ActionForm
              action={revokeKey}
              fields={fields}
              submitLabel="Revoke"
              confirmation="Programs using it stop working at once. This cannot be undone."
            />
          </section>
        </>
      )}
    </WorkspaceShell>
  );
}
