import { Connections } from '@/components/workspace/connections';
import { PageHead, Shell } from '@/components/workspace/shell';
import { getConnections, getConnectionsUsage, type ConnectionWithUsage } from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';

export const metadata = { title: 'Connections', robots: { index: false } };

const HELP = [
  'A connection is a provider account this workspace can use, such as an OpenCode Go plan or an OpenRouter key.',
  'Each provider can be connected once. Remove a connection to use a different key for it.',
  'Plan usage and renewal are reported by the provider when known. When a time is unknown, this page says unknown instead of guessing.',
];

export default async function ConnectionsPage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  const loaded = await load(workspaceId, '/connections');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const [found, plans] = await Promise.all([
    getConnections(workspace.id),
    getConnectionsUsage(workspace.id),
  ]);
  if (!found.ok) return <Problem what="Connections" why={found} email={me.email} />;
  const byId = plans.ok ? new Map(plans.value.connections.map((each) => [each.id, each])) : null;
  const connections: ConnectionWithUsage[] = found.value.connections.map((each) => {
    const plan = byId?.get(each.id);
    return {
      ...each,
      supported: plan?.supported ?? false,
      usage: plan?.usage ?? null,
    };
  });
  const manages = workspace.role === 'owner' || workspace.role === 'admin';

  return (
    <Shell email={me.email} workspace={workspace} page="/connections">
      <PageHead title="Connections" help={HELP}>
        The provider accounts this workspace can use.
      </PageHead>
      <Connections
        workspace={workspace.id}
        connections={connections}
        providers={found.value.providers}
        available={found.value.available}
        canManage={manages}
      />
    </Shell>
  );
}
