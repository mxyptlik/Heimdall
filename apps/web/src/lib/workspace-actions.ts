'use server';

import { modelCount } from './model-count';
import { revalidatePath } from 'next/cache';
import { cookies, headers } from 'next/headers';
import { redirect } from 'next/navigation';
import type { ActionState } from './action-state';
import { CONNECTION_ERRORS, MODEL_ERRORS } from './connection-controls';
import { targetFrom } from './connection-targets';
import { api, type Connection, type Routing } from './workspace-api';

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

const NONE_CHOSEN = 'Choose at least one model from the list, or allow any model.';

/** Whether "Only models I choose" was picked without choosing one, which would mean any model. */
function noneChosen(form: FormData): boolean {
  return text(form, 'scope') === 'some' && names(form, 'models').length === 0;
}

/** Whether a key was to be kept to connections without choosing one, which would mean any. */
function noKeyTarget(form: FormData): boolean {
  return text(form, 'connection_scope') === 'some' && names(form, 'targets').length === 0;
}

/** Whether the same connections are chosen. `ordered` also asks for the same order. */
function sameTargets(now: string[], before: string[], ordered = false): boolean {
  const read = (list: string[]) => (ordered ? list : [...list].sort()).join();
  return read(now) === read(before);
}

/** The connections a key is kept to, only if its form changed them. */
function keyTargets(form: FormData): Record<string, unknown> {
  const scope = text(form, 'connection_scope');
  if (!scope) return {};
  const chosen = scope === 'some' ? names(form, 'targets') : [];
  // Sending them unchanged could be refused, and would stop every other setting being saved.
  if (sameTargets(chosen, names(form, 'targets_before'))) return {};
  return { connection_targets: chosen.map(targetFrom) };
}

export async function createKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  if (noneChosen(form)) return { ok: false, message: NONE_CHOSEN };
  if (noKeyTarget(form)) return { ok: false, message: CONNECTION_ERRORS.needConnections };
  return change<{ key: string }>(form, '/keys', 'POST', keySettings(form), ({ key }) => ({
    message: '',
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
    // Only a new key has this. It cannot be changed later.
    ...(text(form, 'access') ? { access: text(form, 'access') } : {}),
    models: text(form, 'scope') === 'any' ? [] : names(form, 'models'),
    limit_usd: limit || null,
    limit_period: text(form, 'period') || null,
    requests_per_minute: perMinute ? Number(perMinute) : null,
    ...keyTargets(form),
    ...(days === 'keep' ? {} : { expires_in_days: days ? Number(days) : null }),
  };
}

function keyPath(form: FormData): string {
  return `/keys/${encodeURIComponent(text(form, 'key'))}`;
}

export async function changeKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  if (noneChosen(form)) return { ok: false, message: NONE_CHOSEN };
  if (noKeyTarget(form)) return { ok: false, message: CONNECTION_ERRORS.needConnections };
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
        ? `The old key works until ${until.slice(0, 16).replace('T', ' ')} UTC.`
        : 'The old key no longer works.',
      secret: key,
    }),
  );
}

export async function revokeKey(_: ActionState | null, form: FormData): Promise<ActionState> {
  return change(form, keyPath(form), 'DELETE', undefined, () => ({ message: 'Key deleted.' }));
}

export async function invite(_: ActionState | null, form: FormData): Promise<ActionState> {
  const email = text(form, 'email');
  const site = (await headers()).get('origin') ?? '';
  return change<{ emailed: boolean }>(
    form,
    '/invitations',
    'POST',
    { email, role: text(form, 'role') },
    ({ emailed }) =>
      emailed
        ? { message: `Invitation sent to ${email}.` }
        : {
            message: `${email} is invited for 7 days, but this server does not send email. Give them this link and ask them to sign in with that address.`,
            copy: `${site}/workspaces`,
          },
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

/** Remove yourself. */
export async function leave(before: ActionState | null, form: FormData): Promise<ActionState> {
  const result = await removePerson(before, form);
  return result.ok ? { ok: true, message: 'You left the workspace.' } : result;
}

export async function rename(_: ActionState | null, form: FormData): Promise<ActionState> {
  return change(form, '', 'PATCH', { name: text(form, 'name') }, () => ({ message: 'Renamed.' }));
}

export async function setOwnKeyLimit(_: ActionState | null, form: FormData): Promise<ActionState> {
  return change(form, '/own-key-limit', 'PUT', { limit_usd: text(form, 'limit') || null }, () => ({
    message: 'Saved.',
  }));
}

export async function deleteWorkspace(_: ActionState | null, form: FormData): Promise<ActionState> {
  return change(form, '/delete', 'POST', { typed: text(form, 'typed') }, () => ({
    message: 'Workspace deleted.',
  }));
}

export async function deleteAccount(_: ActionState | null, form: FormData): Promise<ActionState> {
  const result = await api('/auth/delete-account', 'POST', { typed: text(form, 'typed') });
  if (!result.ok) return { ok: false, message: result.message };
  await forgetSignIn();
  return { ok: true, message: 'Your account is deleted.' };
}

async function forgetSignIn(): Promise<void> {
  const store = await cookies();
  store.set('heimdall', '', { path: '/', maxAge: 0 });
  store.set('__Host-heimdall', '', { path: '/', maxAge: 0, secure: true });
}

export async function setRouting(_: ActionState | null, form: FormData): Promise<ActionState> {
  if (noneChosen(form)) return { ok: false, message: NONE_CHOSEN };
  const scope = text(form, 'scope');
  const [pinned] = names(form, 'pinned');
  if (scope === 'one' && !pinned) return { ok: false, message: MODEL_ERRORS.needPinned };
  // Each of these is sent only when the form holds it, so what it does not show is kept.
  const mode = text(form, 'connection_mode');
  const chosen = mode === 'any' ? [] : names(form, 'targets');
  // Unchanged ones are left out, so saving something else does not rewrite them. The server keeps
  // a saved one it no longer knows, and refuses only an unknown one that is newly added.
  const moved =
    mode !== '' &&
    (mode !== text(form, 'mode_before') ||
      !sameTargets(chosen, names(form, 'targets_before'), mode === 'prefer'));
  if (moved && mode !== 'any' && chosen.length === 0) {
    return { ok: false, message: CONNECTION_ERRORS.needConnections };
  }
  return change<Routing>(
    form,
    '/routing',
    'PUT',
    {
      setting: text(form, 'setting'),
      models: scope === 'any' || scope === 'one' ? [] : names(form, 'models'),
      ...(scope === 'one' ? { pinned_model: pinned } : {}),
      ...(scope !== 'one' && flag(form, 'had_pin') ? { pinned_model: null } : {}),
      ...(moved ? { connection_mode: mode, connection_targets: chosen.map(targetFrom) } : {}),
      blocked: names(form, 'blocked'),
      no_training: form.get('no_training') === 'on',
      // The version this form was filled from, so another person's change is not overwritten.
      version: text(form, 'version') || null,
    },
    ({ models_left: left, warnings }) => {
      // An older server does not send this warning, or any warnings in some replies.
      const alone = warnings?.find((each) => each.code === 'NO_BACKUP_NOW');
      return {
        message: `Saved. ${alone?.message ?? `Heimdall can choose from ${modelCount(left)}.`}`,
      };
    },
  );
}

function flag(form: FormData, name: string): boolean {
  const value = text(form, name).toLowerCase();
  return value === 'true' || value === 'on' || value === '1' || value === 'yes';
}

function connectionPath(form: FormData): string {
  return `/connections/${encodeURIComponent(text(form, 'connection'))}`;
}

/** Connect a provider account. The key is sent once on this request and never returned. */
export async function addConnection(_: ActionState | null, form: FormData): Promise<ActionState> {
  const provider = text(form, 'provider');
  const label = text(form, 'label');
  const apiKey = text(form, 'api_key');
  const autoSwitch = form.has('auto_switch') ? flag(form, 'auto_switch') : true;
  return change<Connection>(
    form,
    '/connections',
    'POST',
    { provider, label, api_key: apiKey, auto_switch: autoSwitch },
    (made) => ({ message: `${made.provider_name || made.provider} connected.` }),
  );
}

/** Change a connection's name, whether it is used, or whether a paid one takes over from a plan. */
export async function changeConnection(
  _: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const body: Record<string, unknown> = {};
  if (form.has('label')) body['label'] = text(form, 'label');
  if (form.has('enabled')) body['enabled'] = flag(form, 'enabled');
  if (form.has('auto_switch')) body['auto_switch'] = flag(form, 'auto_switch');
  if (Object.keys(body).length === 0) return { ok: false, message: 'Nothing to change.' };
  return change<Connection>(form, connectionPath(form), 'PATCH', body, () => ({
    message:
      'label' in body
        ? 'Renamed.'
        : 'enabled' in body
          ? body['enabled']
            ? 'Connection turned on.'
            : 'Connection turned off.'
          : body['auto_switch']
            ? 'Auto-switch turned on.'
            : 'Auto-switch turned off.',
  }));
}

export async function removeConnection(
  _: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  return change(form, connectionPath(form), 'DELETE', undefined, () => ({
    message: 'Connection deleted.',
  }));
}

/** The whole list, in its new order. A refusal reads the list again: it has likely changed. */
export async function reorderConnections(
  _: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const ids = text(form, 'order').split(',').filter(Boolean);
  // In the query, which an older server ignores; in the body it would refuse the request.
  const seen = new URLSearchParams(
    text(form, 'seen')
      .split(',')
      .filter(Boolean)
      .map((id) => ['seen', id]),
  ).toString();
  const path = `/connections/order${seen ? `?${seen}` : ''}`;
  const result = await change(form, path, 'PUT', { connection_ids: ids }, () => ({
    message: 'Order saved.',
  }));
  if (!result.ok) revalidatePath('/workspaces', 'layout');
  return result;
}

export async function setModelOff(_: ActionState | null, form: FormData): Promise<ActionState> {
  const off = text(form, 'off') === 'true';
  const body = { model: text(form, 'model'), off };
  const result = await change(form, `${connectionPath(form)}/models-off`, 'PUT', body, () => ({
    message: off ? 'Model turned off.' : 'Model turned on.',
  }));
  if (!result.ok) revalidatePath('/workspaces', 'layout');
  return result;
}

export async function signOut(form: FormData): Promise<void> {
  const everywhere = form.get('everywhere') === 'true';
  const result = await api(`/auth/sign-out${everywhere ? '?everywhere=true' : ''}`, 'POST');
  // If the API could not end the sign-in, say so instead of only clearing this browser.
  if (!result.ok && result.status !== 401) redirect('/workspaces?problem=SIGN_OUT_FAILED');
  await forgetSignIn();
  redirect('/workspaces');
}
