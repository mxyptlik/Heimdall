import { LocalTime } from '@/components/workspace/local-time';
import {
  CancelInvitation,
  Invite,
  Leave,
  MemberActions,
} from '@/components/workspace/people-dialogs';
import { PageHead, Shell } from '@/components/workspace/shell';
import { api, ROLES, type People } from '@/lib/workspace-api';
import { load, Problem } from '@/lib/workspace-page';
import { ROLE_TEXT } from '@/lib/workspace-words';

export const metadata = { title: 'People', robots: { index: false } };

export default async function PeoplePage({ params }: { params: Promise<{ workspaceId: string }> }) {
  const { workspaceId } = await params;
  const loaded = await load(workspaceId, '/people');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const found = await api<People>(`/v1/workspaces/${encodeURIComponent(workspace.id)}/members`);
  if (!found.ok) return <Problem what="People" why={found} email={me.email} />;
  const { members, invited } = found.value;
  const owner = workspace.role === 'owner';
  const manages = owner || workspace.role === 'admin';
  const roles = ROLES.filter((each) => owner || each !== 'owner');
  const owners = members.filter((each) => each.role === 'owner').length;

  return (
    <Shell email={me.email} workspace={workspace} page="/people">
      <PageHead
        title="People"
        action={
          manages && workspace.status === 'active' ? (
            <Invite workspace={workspace.id} roles={roles} />
          ) : null
        }
        help={ROLES.map((role) => `${ROLE_TEXT[role].name}: ${ROLE_TEXT[role].can}`)}
      >
        Who can open this workspace.
      </PageHead>
      <ul className="hd-rows">
        {members.map((person) => {
          const self = person.id === me.id;
          const last = person.role === 'owner' && owners === 1;
          return (
            <li key={person.id} className="hd-row">
              <span className="min-w-0 flex-1 basis-56 [overflow-wrap:anywhere]">
                {person.email} {self ? <span className="hd-hint">(you)</span> : null}
                <span className="hd-hint block">
                  {ROLE_TEXT[person.role].name}
                  {last ? '. A workspace always needs one.' : ''}
                </span>
              </span>
              <span className="flex flex-wrap gap-3">
                {self ? (
                  last ? null : (
                    <Leave workspace={workspace.id} me={me.id} />
                  )
                ) : manages && (owner || person.role !== 'owner') ? (
                  <MemberActions workspace={workspace.id} person={person} roles={roles} />
                ) : null}
              </span>
            </li>
          );
        })}
      </ul>
      {invited.length > 0 ? (
        <section aria-labelledby="waiting" className="grid gap-3">
          <h2 id="waiting">Waiting to join</h2>
          <ul className="hd-rows">
            {invited.map((each) => (
              <li key={each.email} className="hd-row">
                <span className="min-w-0 flex-1 basis-56 [overflow-wrap:anywhere]">
                  {each.email}
                  <span className="hd-hint block">
                    {ROLE_TEXT[each.role].name}. Must join by{' '}
                    <LocalTime at={each.expires_at} only="date" />
                  </span>
                </span>
                {owner || each.role !== 'owner' ? (
                  <CancelInvitation workspace={workspace.id} email={each.email} />
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </Shell>
  );
}
