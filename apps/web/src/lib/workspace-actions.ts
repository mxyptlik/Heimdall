'use server';

import { revalidatePath } from 'next/cache';
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';
import type { ActionState } from './console-actions';
import { api, type Routing } from './workspace-api';

/** Changes made on the `/workspaces` pages. Each passes one request to the API. */

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === 'string' ? value.trim() : '';
}

function base(form: FormData): string {
  return `/v1/workspaces/${encodeURIComponent(text(form, 'workspace'))}`;
}

async function change<T>(
  form: FormData,
  path: string,
  method: string,
  body: unknown,
  done: (value: T) => Omit<ActionState, 'ok'>,
): Promise<ActionState> {
  const result = await api<T>(`${base(form)}${path}`, method, body);
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/workspaces', 'layout');
  return { ok: true, ...done(result.value) };
}

export async function createKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  const days = text(form, 'days');
  return change<{ key: string }>(
    form,
    '/keys',
    'POST',
    { name: text(form, 'name'), expires_in_days: days ? Number(days) : null },
    ({ key }) => ({ message: 'Key created.', secret: key }),
  );
}

export async function revokeKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  return change(
    form,
    `/keys/${encodeURIComponent(text(form, 'key'))}`,
    'DELETE',
    undefined,
    () => ({
      message: 'Key revoked.',
    }),
  );
}

export async function invite(_: ActionState | null, form: FormData): Promise<ActionState> {
  const email = text(form, 'email');
  return change<{ emailed: boolean }>(
    form,
    '/invitations',
    'POST',
    { email, role: text(form, 'role') },
    ({ emailed }) => ({
      message: emailed
        ? `Invitation emailed to ${email}.`
        : `${email} is invited, but no email was sent. Ask them to open this site's /workspaces page and sign in with Google.`,
    }),
  );
}

export async function cancelInvitation(
  _: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const path = `/invitations/${encodeURIComponent(text(form, 'email'))}`;
  return change(form, path, 'DELETE', undefined, () => ({ message: 'Invitation cancelled.' }));
}

export async function changeRole(_: ActionState | null, form: FormData): Promise<ActionState> {
  const path = `/members/${encodeURIComponent(text(form, 'member'))}`;
  return change(form, path, 'PATCH', { role: text(form, 'role') }, () => ({
    message: 'Role changed.',
  }));
}

export async function removePerson(_: ActionState | null, form: FormData): Promise<ActionState> {
  const path = `/members/${encodeURIComponent(text(form, 'member'))}`;
  return change<{ keys_revoked: readonly string[] }>(
    form,
    path,
    'DELETE',
    undefined,
    ({ keys_revoked: keys }) => ({
      message:
        keys.length === 0
          ? 'Removed. They had no working keys.'
          : `Removed. These keys no longer work: ${keys.join(', ')}.`,
    }),
  );
}

export async function setTraining(_: ActionState | null, form: FormData): Promise<ActionState> {
  const refuse = form.get('no_training') === 'on';
  // Saving replaces every choice, so the others are read first and sent back unchanged.
  const now = await api<Routing>(`${base(form)}/routing`);
  if (!now.ok) return { ok: false, message: now.message };
  const { setting, models, blocked, version } = now.value;
  return change(
    form,
    '/routing',
    'PUT',
    { setting, models, blocked, no_training: refuse, version },
    () => ({
      message: refuse
        ? 'Saved. Companies that store prompts or train on them no longer answer your requests.'
        : 'Saved. Every company may be used, including those that train on prompts.',
    }),
  );
}

export async function signOut(): Promise<void> {
  const result = await api('/auth/sign-out', 'POST');
  // If the API could not end the sign-in, say so instead of only clearing this browser.
  if (!result.ok && result.status !== 401) redirect('/workspaces?problem=SIGN_OUT_FAILED');
  const store = await cookies();
  store.set('heimdall', '', { path: '/', maxAge: 0 });
  store.set('__Host-heimdall', '', { path: '/', maxAge: 0, secure: true });
  redirect('/workspaces');
}
