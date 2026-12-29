'use client';

import type { People, Role } from '@/lib/workspace-api';
import {
  cancelInvitation,
  changeRole,
  invite,
  leave,
  removePerson,
  rename,
  setOwnKeyLimit,
} from '@/lib/workspace-actions';
import { ROLE_TEXT } from '@/lib/workspace-words';
import { RadioCards } from './choices';
import { FormDialog } from './form-dialog';

function Roles({ roles, initial }: { roles: readonly Role[]; initial: Role }) {
  return (
    <RadioCards
      name="role"
      legend="What may they do?"
      initial={initial}
      options={roles.map((value) => ({ value, ...ROLE_TEXT[value] }))}
    />
  );
}

export function Invite({ workspace, roles }: { workspace: string; roles: readonly Role[] }) {
  return (
    <FormDialog
      trigger="Invite someone"
      look="main"
      title="Invite someone"
      action={invite}
      fields={{ workspace }}
      submit="Send invitation"
    >
      <div className="hd-field">
        <label htmlFor="invite-email">Their Google email</label>
        <input id="invite-email" name="email" type="email" required autoComplete="off" />
        <small>A Gmail or Google Workspace address. They sign in with it.</small>
      </div>
      <Roles roles={roles} initial="developer" />
    </FormDialog>
  );
}

type Member = People['members'][number];

export function MemberActions({
  workspace,
  person,
  roles,
}: {
  workspace: string;
  person: Member;
  roles: readonly Role[];
}) {
  const fields = { workspace, member: person.id };
  return (
    <>
      <FormDialog
        trigger="Change role"
        title={`Change role for ${person.email}`}
        action={changeRole}
        fields={fields}
        submit="Save"
      >
        <Roles roles={roles} initial={person.role} />
      </FormDialog>
      <FormDialog
        trigger="Remove"
        look="danger"
        danger
        title={`Remove ${person.email}?`}
        action={removePerson}
        fields={fields}
        submit="Remove"
      >
        <p>
          They lose access at once, and every key they made stops working. If a program needs one of
          those keys, give it a new key first.
        </p>
      </FormDialog>
    </>
  );
}

export function Leave({ workspace, me }: { workspace: string; me: string }) {
  return (
    <FormDialog
      trigger="Leave"
      look="danger"
      danger
      title="Leave this workspace?"
      action={leave}
      fields={{ workspace, member: me }}
      submit="Leave"
      goTo="/workspaces"
    >
      <p>
        You lose access at once, and the keys you made stop working. Someone must invite you to come
        back.
      </p>
    </FormDialog>
  );
}

export function CancelInvitation({ workspace, email }: { workspace: string; email: string }) {
  return (
    <FormDialog
      trigger="Take back"
      title="Take back this invitation?"
      danger
      action={cancelInvitation}
      fields={{ workspace, email }}
      submit="Take back"
    >
      <p>{email} will not be able to join. You can invite them again later.</p>
    </FormDialog>
  );
}

export function OwnKeyLimit({ workspace, limit }: { workspace: string; limit: string | null }) {
  return (
    <FormDialog
      trigger="Change limit"
      title="Limit for your own provider keys"
      action={setOwnKeyLimit}
      fields={{ workspace }}
      submit="Save"
    >
      <div className="hd-field">
        <label htmlFor="own-key-limit">Most they may cost in all, in US dollars</label>
        <input
          id="own-key-limit"
          name="limit"
          inputMode="decimal"
          defaultValue={limit === null ? '' : String(Number(limit))}
        />
        <p className="hd-hint">Leave empty for no limit. It does not start again each month.</p>
        <p className="hd-hint">
          A plan is never stopped by it. A plan that charges your balance can go past the limit.
        </p>
      </div>
    </FormDialog>
  );
}

export function Rename({ workspace, name }: { workspace: string; name: string }) {
  return (
    <FormDialog
      trigger="Rename"
      title="Rename workspace"
      action={rename}
      fields={{ workspace }}
      submit="Save"
    >
      <div className="hd-field">
        <label htmlFor="workspace-name">Name</label>
        <input id="workspace-name" name="name" required maxLength={100} defaultValue={name} />
      </div>
    </FormDialog>
  );
}
