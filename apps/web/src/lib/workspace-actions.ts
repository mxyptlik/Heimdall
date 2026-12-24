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
  return change<{ key: string }>(form, '/keys', 'POST', keySettings(form), ({ key }) => ({
    message: 'Key created.',
    secret: key,
  }));
}

/** Model names, one on each line or split by commas. */
function names(form: FormData, field: string): string[] {
  return text(form, field)
    .split(/[\s,]+/)
    .filter(Boolean);
}

/** The settings on a key's form. An expiry of `keep` is left as it is. */
function keySettings(form: FormData): Record<string, unknown> {
  const [days, limit, perMinute] = ['days', 'limit', 'per_minute'].map((name) => text(form, name));
  return {
    name: text(form, 'name'),
    access: text(form, 'access') || 'call',
    models: names(form, 'models'),
    limit_usd: limit || null,
    limit_period: text(form, 'period') || null,
    requests_per_minute: perMinute ? Number(perMinute) : null,
    ...(days === 'keep' ? {} : { expires_in_days: days ? Number(days) : null }),
  };
}

function keyPath(form: FormData): string {
  return `/keys/${encodeURIComponent(text(form, 'key'))}`;
}

export async function changeKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  return change(form, keyPath(form), 'PATCH', keySettings(form), () => ({ message: 'Saved.' }));
}

export async function pauseKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  const paused = text(form, 'paused') === 'true';
  return change(form, keyPath(form), 'PATCH', { paused }, () => ({
    message: paused ? 'Key paused.' : 'Key works again.',
  }));
}

export async function replaceKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  const hours = Number(text(form, 'grace'));
  return change<{ key: string; old_key_works_until: string | null }>(
    form,
    `${keyPath(form)}/replace`,
    'POST',
    { grace_hours: hours },
    ({ key, old_key_works_until: until }) => ({
      message: until
        ? `Replaced. The old key works until ${until.slice(0, 16).replace('T', ' ')} UTC.`
        : 'Replaced. The old key no longer works.',
      secret: key,
    }),
  );
}

export async function revokeKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  return change(form, keyPath(form), 'DELETE', undefined, () => ({ message: 'Key revoked.' }));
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

export async function setModels(_: ActionState | null, form: FormData): Promise<ActionState> {
  // Saving replaces every choice, so the one about training is read first and sent back unchanged.
  const now = await api<Routing>(`${base(form)}/routing`);
  if (!now.ok) return { ok: false, message: now.message };
  return change<Routing>(
    form,
    '/routing',
    'PUT',
    {
      setting: text(form, 'setting'),
      models: names(form, 'models'),
      blocked: names(form, 'blocked'),
      no_training: now.value.no_training,
      // The version this form was filled from, so another person's change is not overwritten.
      version: text(form, 'version') || null,
    },
    ({ models_left: left, warnings }) => ({
      message: [
        `Saved. Heimdall can choose from ${left} models.`,
        ...warnings.map((each) => each.message),
      ].join(' '),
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
