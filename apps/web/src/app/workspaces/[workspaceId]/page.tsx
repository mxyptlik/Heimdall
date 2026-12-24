import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ActionForm } from '@/components/action-form';
import { WorkspaceShell } from '@/components/workspace-shell';
import {
  cancelInvitation,
  changeRole,
  createKey,
  invite,
  removePerson,
  revokeKey,
  setTraining,
} from '@/lib/workspace-actions';
import {
  api,
  dollars,
  ROLES,
  type Key,
  type Me,
  type People,
  type Role,
  type Routing,
  type Workspace,
} from '@/lib/workspace-api';

export const metadata = { title: 'Workspace', robots: { index: false } };

const day = (when: string | null) => (when ? when.slice(0, 10) : '—');

function keyStatus(key: Key): 'Active' | 'Revoked' | 'Expired' {
  if (key.revoked_at) return 'Revoked';
  return key.expires_at && Date.parse(key.expires_at) <= Date.now() ? 'Expired' : 'Active';
}

function RoleChoice({ id, roles }: { id: string; roles: readonly Role[] }) {
  return (
    <div className="heimdall-field">
      <label htmlFor={id}>Role</label>
      <select id={id} name="role" defaultValue="developer">
        {roles.map((role) => (
          <option key={role}>{role}</option>
        ))}
      </select>
    </div>
  );
}

function PersonChoice({ id, people }: { id: string; people: People['members'] }) {
  return (
    <div className="heimdall-field">
      <label htmlFor={id}>Person</label>
      <select id={id} name="member" required defaultValue="">
        <option value="" disabled>
          Choose a person
        </option>
        {people.map((person) => (
          <option key={person.id} value={person.id}>
            {person.email} ({person.role})
          </option>
        ))}
      </select>
    </div>
  );
}

export default async function WorkspacePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  const path = `/v1/workspaces/${encodeURIComponent(workspaceId)}`;
  const [me, found] = await Promise.all([api<Me>('/auth/me'), api<Workspace>(path)]);
  if (!me.ok && me.status === 401) redirect('/workspaces');
  if (!me.ok || !found.ok) {
    const problem = !me.ok ? me : (found as Extract<typeof found, { ok: false }>);
    return (
      <WorkspaceShell {...(me.ok ? { email: me.value.email } : {})}>
        <h1>{problem.status === 404 ? 'Workspace not found' : 'Something went wrong'}</h1>
        <p role="alert">{problem.message}</p>
        <Link href="/workspaces">All workspaces</Link>
      </WorkspaceShell>
    );
  }

  const workspace = found.value;
  const { role } = workspace;
  const managesKeys = role !== 'viewer';
  const managesPeople = role === 'owner' || role === 'admin';
  const active = workspace.status === 'active';
  const [keys, people, routing] = await Promise.all([
    managesKeys ? api<{ keys: readonly Key[] }>(`${path}/keys`) : null,
    api<People>(`${path}/members`),
    api<Routing>(`${path}/routing`),
  ]);
  const grantable = role === 'owner' ? ROLES : ROLES.filter((each) => each !== 'owner');
  const members = people.ok ? people.value.members : [];
  const changeable = members.filter((each) => role === 'owner' || each.role !== 'owner');
  const fields = { workspace: workspace.id };

  return (
    <WorkspaceShell email={me.value.email}>
      <p>
        <Link href="/workspaces">All workspaces</Link>
      </p>
      <h1>{workspace.name}</h1>
      {active ? null : (
        <p role="alert" className="heimdall-notice">
          This workspace is suspended. Its keys do not work until the operator reactivates it.
        </p>
      )}
      <dl>
        <dt>Your role</dt>
        <dd>{role}</dd>
        <dt>Spent</dt>
        <dd>
          {dollars(workspace.spent)} of {dollars(workspace.cap)}
        </dd>
        <dt>Set aside for running calls</dt>
        <dd>{dollars(workspace.held)}</dd>
        <dt>Limits</dt>
        <dd>
          {workspace.requests_per_minute} requests a minute, {workspace.concurrent_requests} running
          at once
        </dd>
      </dl>

      {keys === null ? null : (
        <section aria-labelledby="keys">
          <h2 id="keys">API keys</h2>
          {!keys.ok ? (
            <p role="alert">{keys.message}</p>
          ) : keys.value.keys.length === 0 ? (
            <p>No keys yet.</p>
          ) : (
            <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="API keys table">
              <table aria-label="API keys">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Ends in</th>
                    <th scope="col">Status</th>
                    <th scope="col">Created</th>
                    <th scope="col">Expires</th>
                    <th scope="col">Last used</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {keys.value.keys.map((key) => (
                    <tr key={key.id}>
                      <td>{key.name}</td>
                      <td>
                        <code>{key.ending}</code>
                      </td>
                      <td>{keyStatus(key)}</td>
                      <td>{day(key.created_at)}</td>
                      <td>{day(key.expires_at)}</td>
                      <td>{day(key.last_used_at)}</td>
                      <td>
                        {keyStatus(key) !== 'Active' || key.environment ? (
                          '—'
                        ) : (
                          <ActionForm
                            action={revokeKey}
                            fields={{ ...fields, key: key.id }}
                            submitLabel="Revoke"
                            confirmation={`Programs using "${key.name}" will stop working at once.`}
                          />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {active ? (
            <section className="heimdall-card" aria-labelledby="new-key">
              <h3 id="new-key">Create a key</h3>
              <ActionForm
                action={createKey}
                fields={fields}
                submitLabel="Create key"
                secretLabel="New API key:"
              >
                <div className="heimdall-field">
                  <label htmlFor="key-name">Name</label>
                  <input id="key-name" name="name" required maxLength={100} />
                </div>
                <div className="heimdall-field">
                  <label htmlFor="key-days">Days until it expires (optional)</label>
                  <input id="key-days" name="days" type="number" min={1} max={365} />
                </div>
              </ActionForm>
            </section>
          ) : null}
        </section>
      )}

      <section aria-labelledby="training">
        <h2 id="training">Your data</h2>
        <p>
          Some companies that run models, mostly the free ones, store what you send or train on it.
          Refusing them leaves fewer models, and few or no free ones. This is about the models that
          answer you. Heimdall may also use a model of its own to see what kind of work a request
          is. Whoever runs this server chooses that one.
        </p>
        {!routing.ok ? (
          <p role="alert">{routing.message}</p>
        ) : managesPeople ? (
          <ActionForm action={setTraining} fields={fields} submitLabel="Save">
            <label htmlFor="no-training">
              <input
                id="no-training"
                key={String(routing.value.no_training)}
                type="checkbox"
                name="no_training"
                defaultChecked={routing.value.no_training}
              />{' '}
              Never let companies that store or train on our data answer our requests
            </label>
          </ActionForm>
        ) : (
          <p>
            {routing.value.no_training
              ? 'This workspace refuses those companies.'
              : 'This workspace allows those companies.'}
          </p>
        )}
      </section>

      <section aria-labelledby="people">
        <h2 id="people">People</h2>
        {people.ok ? null : <p role="alert">{people.message}</p>}
        <ul>
          {members.map((person) => (
            <li key={person.id}>
              {person.email}: {person.role}
            </li>
          ))}
        </ul>
        {people.ok && people.value.invited.length > 0 ? (
          <>
            <h3>Waiting to join</h3>
            <ul>
              {people.value.invited.map((each) => (
                <li key={each.email}>
                  {each.email}: {each.role}, until {day(each.expires_at)}
                  {role === 'owner' || each.role !== 'owner' ? (
                    <ActionForm
                      action={cancelInvitation}
                      fields={{ ...fields, email: each.email }}
                      submitLabel="Cancel invitation"
                    />
                  ) : null}
                </li>
              ))}
            </ul>
          </>
        ) : null}
        {managesPeople ? (
          <>
            {active ? (
              <section className="heimdall-card" aria-labelledby="invite">
                <h3 id="invite">Invite someone</h3>
                <p>They need a Gmail or Google Workspace address.</p>
                <ActionForm action={invite} fields={fields} submitLabel="Invite">
                  <div className="heimdall-field">
                    <label htmlFor="invite-email">Email</label>
                    <input id="invite-email" name="email" type="email" required />
                  </div>
                  <RoleChoice id="invite-role" roles={grantable} />
                </ActionForm>
              </section>
            ) : null}
            <section className="heimdall-card" aria-labelledby="change-role">
              <h3 id="change-role">Change a role</h3>
              <ActionForm action={changeRole} fields={fields} submitLabel="Change role">
                <PersonChoice id="role-person" people={changeable} />
                <RoleChoice id="role-next" roles={grantable} />
              </ActionForm>
            </section>
            <section className="heimdall-card" aria-labelledby="remove">
              <h3 id="remove">Remove someone</h3>
              <ActionForm
                action={removePerson}
                fields={fields}
                submitLabel="Remove"
                confirmation="They lose access at once, and every key they created stops working. Replace keys your programs rely on first."
              >
                <PersonChoice id="remove-person" people={changeable} />
              </ActionForm>
            </section>
          </>
        ) : null}
      </section>
    </WorkspaceShell>
  );
}
