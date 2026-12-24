import Link from 'next/link';
import { Connect } from '@/components/workspace/connect';
import { PageHead, Shell } from '@/components/workspace/shell';
import { agentAddress } from '@/lib/workspace-api';
import { load } from '@/lib/workspace-page';

export const metadata = { title: 'Connect an agent', robots: { index: false } };

export default async function ConnectPage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  const loaded = await load(workspaceId, '/connect');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
  return (
    <Shell email={me.email} workspace={workspace} page="/connect">
      <PageHead title="Connect an agent">
        Your agent keeps working as before. It only sends its requests to Heimdall instead.
      </PageHead>
      <div className="hd-panel">
        <Connect address={agentAddress()} />
      </div>
      <p>
        After its first request, look at <Link href={`${home}/logs`}>Requests</Link> to see which
        model answered.
      </p>
    </Shell>
  );
}
