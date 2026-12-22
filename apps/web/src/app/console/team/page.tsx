import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { changeRoleAction, inviteMemberAction, removeMemberAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Team', alternates: { canonical: '/console/team' } };

interface Member {
  readonly membershipId: string;
  readonly email: string;
  readonly displayName: string | null;
  readonly role: string;
  readonly status: string;
  readonly joinedAt: string;
}

/**
 * Team members (FE049). Lists memberships with their role and status. Invite,
 * resend, revoke, role change and removal are server-authorized operations
 * (FE016); the actions arrive with FE049's forms, and this page never renders a
 * control it cannot fulfil.
 */
export default async function TeamPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<readonly Member[]>(params.workspace, async (ctx) => {
    const list = await consoleApi<{ members: readonly Member[] }>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/members`,
      { cookieHeader: ctx.cookieHeader },
    );
    return list.ok ? { ok: true, value: list.value.members } : list;
  });
  if (page === null) redirect('/signin?returnTo=/console/team');
  if ('error' in page) {
    const status = page.error.status;
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Team</h1>
        <div className="heimdall-notice" role="alert">
          {status === 403
            ? 'Your role cannot view members of this workspace.'
            : `${page.error.message} (HTTP ${status})`}
        </div>
      </ConsoleShell>
    );
  }

  const canManage = ['owner', 'admin'].includes(
    page.workspaces.find((w) => w.workspaceId === page.activeWorkspaceId)?.role ?? '',
  );
  const members = page.data ?? [];
  const owners = members.filter((m) => m.role === 'owner' && m.status === 'active').length;
  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Team</h1>
      <p className="heimdall-lede">
        Manage who can work in this workspace and the role each person holds. Membership does not
        grant platform-administrator access.
      </p>
      {members.length === 0 ? (
        <p role="status">No members are visible to your role.</p>
      ) : (
        <>
          <table tabIndex={0}>
            <caption>Workspace members</caption>
            <thead>
              <tr>
                <th scope="col">Member</th>
                <th scope="col">Role</th>
                <th scope="col">Status</th>
                <th scope="col">Joined</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {members.map((member) => (
                <tr key={member.membershipId}>
                  <td>{member.displayName ?? member.email}</td>
                  <td>{member.role}</td>
                  <td>{member.status}</td>
                  <td>{new Date(member.joinedAt).toISOString().slice(0, 10)}</td>
                  <td>
                    {!canManage || member.role === 'owner' ? (
                      '—'
                    ) : (
                      <ActionForm
                        action={removeMemberAction}
                        fields={{
                          workspaceId: page.activeWorkspaceId,
                          membershipId: member.membershipId,
                        }}
                        submitLabel="Remove"
                      />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {owners <= 1 ? (
            <p className="heimdall-notice" role="status">
              This workspace has a single owner. The last owner cannot be removed or demoted —
              ownership must be transferred explicitly.
            </p>
          ) : null}
        </>
      )}
      <p className="heimdall-notice" role="status">
        Invitations are single-use and addressed to one exact email; an invitation cannot be
        accepted by a different account and never widens a role from client input.
      </p>
      {page.activeWorkspaceId && canManage ? (
        <>
          <section className="heimdall-card" aria-labelledby="invite-member">
            <h2 id="invite-member">Invite a member</h2>
            <ActionForm
              action={inviteMemberAction}
              fields={{ workspaceId: page.activeWorkspaceId }}
              submitLabel="Create invitation"
            >
              <div className="heimdall-field">
                <label htmlFor="invite-email">Email</label>
                <input id="invite-email" name="email" type="email" required />
              </div>
              <div className="heimdall-field">
                <label htmlFor="invite-role">Role</label>
                <select id="invite-role" name="role" defaultValue="developer">
                  <option value="admin">admin</option>
                  <option value="developer">developer</option>
                  <option value="viewer">viewer</option>
                </select>
              </div>
            </ActionForm>
            <p>
              Invitation delivery depends on this deployment's notification setup; creating an
              invitation does not confirm an email was delivered. Ownership is never granted by an
              invitation. Transferring ownership is a separate, deliberate action so a workspace
              cannot be left ownerless.
            </p>
          </section>
          <section className="heimdall-card" aria-labelledby="change-role">
            <h2 id="change-role">Change a member&apos;s role</h2>
            {members.length === 0 ? (
              <p role="status">No members to change.</p>
            ) : (
              <ActionForm
                action={changeRoleAction}
                fields={{ workspaceId: page.activeWorkspaceId }}
                submitLabel="Change role"
              >
                <div className="heimdall-field">
                  <label htmlFor="role-membership">Member</label>
                  <select
                    id="role-membership"
                    name="membershipId"
                    defaultValue={members[0]?.membershipId}
                  >
                    {members.map((member) => (
                      <option key={member.membershipId} value={member.membershipId}>
                        {member.displayName ?? member.email} ({member.role})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="heimdall-field">
                  <label htmlFor="role-next">New role</label>
                  <select id="role-next" name="role" defaultValue="developer">
                    <option value="admin">admin</option>
                    <option value="developer">developer</option>
                    <option value="viewer">viewer</option>
                  </select>
                </div>
              </ActionForm>
            )}
            <p>
              An admin cannot change an owner&apos;s role; the sole owner cannot be demoted. These
              rules are enforced by the server, not by hiding this form.
            </p>
          </section>
        </>
      ) : (
        <p>
          <a href="/console">
            {page.activeWorkspaceId
              ? 'An owner or admin can manage this team.'
              : 'Create a workspace before inviting a team.'}
          </a>
        </p>
      )}
    </ConsoleShell>
  );
}
