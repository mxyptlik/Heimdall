import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ActionForm } from '@/components/action-form';
import { WorkspaceKeys } from '@/components/workspace-keys';
import { WorkspaceShell } from '@/components/workspace-shell';
import {
  cancelInvitation,
  changeRole,
  invite,
  removePerson,
  setModels,
  setTraining,
} from '@/lib/workspace-actions';
import {
  api,
  day,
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

const SETTINGS = {
  best: 'Best: the strongest model',
  balanced: 'Balanced: the cheapest of those close to the strongest',
  save: 'Save: cheaper still, but good enough for the work',
} as const;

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
      <p>
        <Link href={`/workspaces/${encodeURIComponent(workspace.id)}/logs`}>See every request</Link>
        {' · '}
        <Link href="/setup">Connect your agent</Link>
      </p>

      {keys === null ? null : (
        <WorkspaceKeys workspace={workspace.id} active={active} keys={keys} />
      )}

      <section aria-labelledby="models">
        <h2 id="models">Models</h2>
        {!routing.ok ? (
          <p role="alert">{routing.message}</p>
        ) : managesPeople ? (
          <ActionForm
            action={setModels}
            fields={{ ...fields, version: routing.value.version }}
            submitLabel="Save models"
          >
            <div className="heimdall-field">
              <label htmlFor="models-setting">What to aim for</label>
              <select
                id="models-setting"
                key={routing.value.setting}
                name="setting"
                defaultValue={routing.value.setting}
              >
                {Object.entries(SETTINGS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            <div className="heimdall-field">
              <label htmlFor="models-only">
                Only these models, one on each line. Empty means any model
              </label>
              <textarea
                id="models-only"
                key={routing.value.models.join()}
                name="models"
                rows={3}
                placeholder="anthropic/claude-opus-5.6"
                defaultValue={routing.value.models.join('\n')}
              />
            </div>
            <div className="heimdall-field">
              <label htmlFor="models-never">Never these models, one on each line</label>
              <textarea
                id="models-never"
                key={routing.value.blocked.join()}
                name="blocked"
                rows={3}
                defaultValue={routing.value.blocked.join('\n')}
              />
            </div>
          </ActionForm>
        ) : (
          <dl>
            <dt>Aims for</dt>
            <dd>{SETTINGS[routing.value.setting as keyof typeof SETTINGS]}</dd>
            <dt>Only these models</dt>
            <dd>{routing.value.models.join(', ') || 'Any'}</dd>
            <dt>Never these models</dt>
            <dd>{routing.value.blocked.join(', ') || 'None'}</dd>
          </dl>
        )}
      </section>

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
