'use server';

import { revalidatePath } from 'next/cache';
import { getOperatorSession } from './operator-session';

/**
 * Operator write actions (FE072). Thin adapters over the gateway's operator
 * endpoints: the gateway enforces operator authority, CSRF, validation and
 * auditing, so a form here cannot bypass any control.
 */
const API_BASE = process.env['HEIMDALL_CONSOLE_API_URL'] ?? 'http://127.0.0.1:8080';

export interface OperatorActionState {
  readonly ok: boolean;
  readonly message: string;
}

async function call(
  path: string,
  method: 'POST' | 'DELETE',
  body: unknown,
): Promise<{ ok: true } | { ok: false; message: string }> {
  const session = await getOperatorSession();
  if (!session) return { ok: false, message: 'Operator session expired. Sign in again.' };
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method,
      headers: {
        cookie: session.cookieHeader,
        'content-type': 'application/json',
        accept: 'application/json',
        'x-csrf-token': session.csrfToken,
      },
      body: JSON.stringify(body),
      cache: 'no-store',
    });
    if (!response.ok) {
      const parsed = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
      return { ok: false, message: parsed.error?.message ?? `HTTP ${response.status}` };
    }
    return { ok: true };
  } catch {
    return { ok: false, message: 'The gateway is unreachable.' };
  }
}

function field(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === 'string' ? value.trim() : '';
}

// --- Support inbox (FE067) -------------------------------------------------

async function supportCall(
  path: string,
  body: unknown,
): Promise<{ ok: true } | { ok: false; message: string }> {
  const session = await getOperatorSession();
  if (!session) return { ok: false, message: 'Operator session expired. Sign in again.' };
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: {
        cookie: session.cookieHeader,
        'content-type': 'application/json',
        accept: 'application/json',
        'x-csrf-token': session.csrfToken,
      },
      body: JSON.stringify(body),
      cache: 'no-store',
    });
    if (!response.ok) {
      const parsed = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
      return { ok: false, message: parsed.error?.message ?? `HTTP ${response.status}` };
    }
    return { ok: true };
  } catch {
    return { ok: false, message: 'The gateway is unreachable.' };
  }
}

/** Assign or unassign a ticket. An empty assignee unassigns it. */
export async function assignTicketAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const ticketId = field(form, 'ticketId');
  const assignee = field(form, 'assigneeAccountId');
  const result = await supportCall(
    `/console/v1/operator/support/tickets/${encodeURIComponent(ticketId)}/assign`,
    { assigneeAccountId: assignee === '' ? null : assignee },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath(`/admin/support/${ticketId}`);
  revalidatePath('/admin/support');
  return { ok: true, message: assignee === '' ? 'Ticket unassigned.' : 'Ticket assigned.' };
}

export async function setTicketStatusAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const ticketId = field(form, 'ticketId');
  const result = await supportCall(
    `/console/v1/operator/support/tickets/${encodeURIComponent(ticketId)}/status`,
    { status: field(form, 'status') },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath(`/admin/support/${ticketId}`);
  revalidatePath('/admin/support');
  return { ok: true, message: 'Status updated.' };
}

/**
 * Post a reply. `visibility=internal` creates an operator-only note that the
 * customer API never returns; the gateway enforces that, not this form.
 */
export async function replyTicketAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const ticketId = field(form, 'ticketId');
  const visibility = field(form, 'visibility') === 'internal' ? 'internal' : 'public';
  const result = await supportCall(
    `/console/v1/operator/support/tickets/${encodeURIComponent(ticketId)}/messages`,
    { body: field(form, 'body'), visibility },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath(`/admin/support/${ticketId}`);
  return {
    ok: true,
    message: visibility === 'internal' ? 'Internal note saved.' : 'Reply sent to the customer.',
  };
}

export async function setRegistrationModeAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const result = await call('/console/v1/operator/registration/mode', 'POST', {
    mode: field(form, 'mode'),
  });
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/admin/registration');
  revalidatePath('/admin');
  return { ok: true, message: `Registration mode set to ${field(form, 'mode')}.` };
}

export async function addAllowlistAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const email = field(form, 'email');
  if (email === '') return { ok: false, message: 'An email is required.' };
  const result = await call('/console/v1/operator/registration/allowlist', 'POST', {
    email,
    note: field(form, 'note') || null,
  });
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/admin/registration');
  return { ok: true, message: `Added ${email} to the allowlist.` };
}

export async function removeAllowlistAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const email = field(form, 'email');
  const result = await call('/console/v1/operator/registration/allowlist', 'DELETE', { email });
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/admin/registration');
  return { ok: true, message: `Removed ${email} from the allowlist.` };
}

export async function setFlagRuleAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const flagId = field(form, 'flagId');
  const scope = field(form, 'scope');
  const scopeId = field(form, 'scopeId');
  const enabled = field(form, 'enabled') === 'true';
  const reason = field(form, 'reason');
  const result = await call(
    `/console/v1/operator/flags/${encodeURIComponent(flagId)}/rules`,
    'POST',
    {
      scope,
      scopeId: scope === 'platform' ? null : scopeId,
      enabled,
      reason,
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/admin/flags');
  return {
    ok: true,
    message: `${flagId}: ${enabled ? 'enabled' : 'disabled'} at ${scope} scope.`,
  };
}

export async function setBudgetCapAction(
  _prev: OperatorActionState | null,
  form: FormData,
): Promise<OperatorActionState> {
  const result = await call('/console/v1/operator/budget/cap', 'POST', {
    capMinor: field(form, 'capMinor'),
    reason: field(form, 'reason'),
  });
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/admin/budget');
  return { ok: true, message: `Test-budget cap set to ${field(form, 'capMinor')} minor units.` };
}
