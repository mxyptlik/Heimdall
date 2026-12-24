'use client';

import { deleteAccount, deleteWorkspace } from '@/lib/workspace-actions';
import { FormDialog } from './form-dialog';

function Typed({ what, value }: { what: string; value: string }) {
  return (
    <div className="hd-field">
      <label htmlFor="delete-typed">
        To confirm, type {what}: <strong className="[overflow-wrap:anywhere]">{value}</strong>
      </label>
      <input id="delete-typed" name="typed" required autoComplete="off" spellCheck={false} />
    </div>
  );
}

export function DeleteWorkspace({ workspace, name }: { workspace: string; name: string }) {
  return (
    <FormDialog
      trigger="Delete workspace"
      look="danger"
      title={`Delete ${name}?`}
      action={deleteWorkspace}
      fields={{ workspace }}
      submit="Delete workspace"
      danger
      goTo="/workspaces?all=1"
    >
      <p>
        Every key stops working and everyone loses access at once. The list of requests and all
        settings are erased soon after. This cannot be undone.
      </p>
      <Typed what="the workspace’s name" value={name} />
    </FormDialog>
  );
}

export function DeleteAccount({ email }: { email: string }) {
  return (
    <FormDialog
      trigger="Delete account"
      look="danger"
      title="Delete your account?"
      action={deleteAccount}
      submit="Delete account"
      danger
      goTo="/workspaces"
    >
      <p>
        You leave every workspace and every key you made stops working at once. Requests made with
        your keys stay in those workspaces, without your name. This cannot be undone.
      </p>
      <Typed what="your email address" value={email} />
    </FormDialog>
  );
}
