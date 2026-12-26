import { modelCount } from '@/lib/model-count';
import { RoutingForm } from '@/components/workspace/routing-form';
import { PageHead, Shell } from '@/components/workspace/shell';
import { connectionText } from '@/lib/connection-targets';
import { api, type Routing, type RoutingOptions } from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';
import { SETTING_TEXT } from '@/lib/workspace-words';

export const metadata = { title: 'Models', robots: { index: false } };

const HELP = [
  'For each new piece of work, Heimdall leaves out models that cannot do it, then picks by what matters most to you.',
  'A conversation stays on the same model while the work stays the same.',
  'An API key can have a shorter list of its own. Never-used models always win.',
];

export default async function ModelsPage({ params }: { params: Promise<{ workspaceId: string }> }) {
  const { workspaceId } = await params;
  const loaded = await load(workspaceId, '/models');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const path = `/v1/workspaces/${encodeURIComponent(workspace.id)}/routing`;
  const [found, options] = await Promise.all([
    api<Routing>(path),
    api<RoutingOptions>(`${path}/options`),
  ]);
  if (!found.ok) return <Problem what="Models" why={found} email={me.email} />;
  const routing = found.value;
  const targets = options.ok ? options.value.available_connection_targets : undefined;
  const manages = workspace.role === 'owner' || workspace.role === 'admin';
  const setting = SETTING_TEXT[routing.setting];
  const gone = routing.no_longer_available ?? [];

  return (
    <Shell email={me.email} workspace={workspace} page="/models">
      <PageHead title="Models" help={HELP}>
        How Heimdall chooses for you. Right now it can choose from {modelCount(routing.models_left)}
        .
      </PageHead>
      {routing.warnings.length + gone.length > 0 ? (
        <div className="hd-notice grid gap-1">
          {routing.warnings.map((each) => (
            <p key={each.code}>{each.message}</p>
          ))}
          {gone.length > 0 ? <p>No longer available: {gone.join(', ')}.</p> : null}
        </div>
      ) : null}
      {manages ? (
        <RoutingForm workspace={workspace.id} saved={routing} targets={targets} />
      ) : (
        <>
          <dl className="hd-facts hd-panel">
            <div>
              <dt>What matters most</dt>
              <dd>{setting?.name ?? routing.setting}</dd>
            </div>
            <div>
              <dt>{routing.pinned_model ? 'One model only' : 'Allowed models'}</dt>
              <dd className="[overflow-wrap:anywhere]">
                {routing.pinned_model ?? (routing.models.join(', ') || 'Any')}
              </dd>
            </div>
            <div>
              <dt>Connections</dt>
              <dd className="[overflow-wrap:anywhere]">
                {connectionText(
                  routing.connection_mode,
                  routing.connection_targets,
                  targets ?? [],
                  'Any',
                )}
              </dd>
            </div>
            <div>
              <dt>Never used</dt>
              <dd className="[overflow-wrap:anywhere]">{routing.blocked.join(', ') || 'None'}</dd>
            </div>
            <div>
              <dt>Data kept out of training</dt>
              <dd>{routing.no_training ? 'Yes' : 'No'}</dd>
            </div>
          </dl>
          <p className="hd-hint">An owner or admin of this workspace can change these.</p>
        </>
      )}
    </Shell>
  );
}
