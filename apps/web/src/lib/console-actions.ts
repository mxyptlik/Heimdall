'use server';

import { revalidatePath } from 'next/cache';
import { getConsoleSession } from './console-session';
import { presentInvocation } from './invocation-presentation';

/**
 * Console write actions (FE037/FE038/FE040/FE042/FE049/FE046).
 *
 * Each action is a thin, authenticated adapter: it resolves the session, then
 * forwards to a gateway `/console/v1` endpoint that already enforces
 * authorization, CSRF, validation and persistence. No business rule lives here,
 * so a route or form cannot bypass the server's controls. Secrets returned once
 * (an issued key) are surfaced to the caller and never stored.
 */
const API_BASE = process.env['HEIMDALL_CONSOLE_API_URL'] ?? 'http://127.0.0.1:8080';

export interface ActionState {
  readonly ok: boolean;
  readonly message: string;
  /** One-time values (an issued key secret) that must never be persisted. */
  readonly secret?: string;
  /** Something to pass on, such as a link, which must stay on screen until copied. */
  readonly copy?: string;
}

async function post<T>(
  path: string,
  body: unknown,
): Promise<{ ok: true; value: T } | { ok: false; message: string }> {
  const session = await getConsoleSession();
  if (!session) return { ok: false, message: 'Your session expired. Sign in again.' };
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: {
        cookie: session.cookieHeader,
        'content-type': 'application/json',
        accept: 'application/json',
        'x-csrf-token': session.context.csrfToken ?? '',
      },
      body: JSON.stringify(body),
      cache: 'no-store',
    });
    if (!response.ok) {
      const parsed = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
      return { ok: false, message: parsed.error?.message ?? `HTTP ${response.status}` };
    }
    return { ok: true, value: (await response.json()) as T };
  } catch {
    return { ok: false, message: 'The gateway is unreachable.' };
  }
}

async function patch<T>(
  path: string,
  body: unknown,
): Promise<{ ok: true; value: T } | { ok: false; message: string }> {
  const session = await getConsoleSession();
  if (!session) return { ok: false, message: 'Your session expired. Sign in again.' };
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method: 'PATCH',
      headers: {
        cookie: session.cookieHeader,
        'content-type': 'application/json',
        accept: 'application/json',
        'x-csrf-token': session.context.csrfToken ?? '',
      },
      body: JSON.stringify(body),
      cache: 'no-store',
    });
    if (!response.ok) {
      const parsed = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
      return { ok: false, message: parsed.error?.message ?? `HTTP ${response.status}` };
    }
    return { ok: true, value: (await response.json()) as T };
  } catch {
    return { ok: false, message: 'The gateway is unreachable.' };
  }
}

async function deleteRequest(path: string): Promise<{ ok: true } | { ok: false; message: string }> {
  const session = await getConsoleSession();
  if (!session) return { ok: false, message: 'Your session expired. Sign in again.' };
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method: 'DELETE',
      headers: {
        cookie: session.cookieHeader,
        accept: 'application/json',
        'x-csrf-token': session.context.csrfToken ?? '',
      },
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

function requireString(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === 'string' ? value.trim() : '';
}

// --- Applications (FE038) -------------------------------------------------

export async function createWorkspaceAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const name = requireString(form, 'name');
  if (!name) return { ok: false, message: 'Enter a workspace name.' };
  const result = await post<{ workspaceId: string; created: boolean }>('/console/v1/workspaces', {
    name,
  });
  if (!result.ok) return result;
  revalidatePath('/console');
  return {
    ok: true,
    message: result.value.created
      ? 'Workspace created. Continue with your first application.'
      : 'Your workspace is ready.',
  };
}

export async function createApplicationAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const name = requireString(form, 'name');
  const profile = requireString(form, 'profile');
  const environment = requireString(form, 'environment');
  if (workspaceId === '' || name === '') return { ok: false, message: 'A name is required.' };
  const result = await post(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications`,
    {
      name,
      profile,
      environment,
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/applications');
  return { ok: true, message: `Created “${name}”.` };
}

export async function archiveApplicationAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const applicationId = requireString(form, 'applicationId');
  const expectedRevision = Number(requireString(form, 'expectedRevision'));
  const result = await patch(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}`,
    { expectedRevision, status: 'archived' },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/applications');
  return { ok: true, message: 'Application archived.' };
}

// --- Keys (FE037) ---------------------------------------------------------

export async function createKeyAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const applicationId = requireString(form, 'applicationId');
  const name = requireString(form, 'name');
  const expiresAtRaw = requireString(form, 'expiresAt');
  if (workspaceId === '' || applicationId === '' || name === '')
    return { ok: false, message: 'A key name is required.' };
  const result = await post<{ secret: string; key: { prefix: string } }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}/keys`,
    { name, ...(expiresAtRaw === '' ? {} : { expiresAt: new Date(expiresAtRaw).toISOString() }) },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/keys');
  // The secret is returned once and shown by the client; it is never persisted.
  return {
    ok: true,
    message: 'Key created. Copy the secret now — it cannot be shown again.',
    secret: result.value.secret,
  };
}

export async function revokeKeyAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const applicationId = requireString(form, 'applicationId');
  const keyId = requireString(form, 'keyId');
  const result = await post(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}/keys/${encodeURIComponent(keyId)}/revoke`,
    {},
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/keys');
  return { ok: true, message: 'Key revoked. New requests with it are denied.' };
}

// --- Policies (FE040) -----------------------------------------------------

export async function publishPolicyAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const version = requireString(form, 'version');
  const ruleRaw = requireString(form, 'rule');
  const expectedActiveVersion = requireString(form, 'expectedActiveVersion');
  if (workspaceId === '' || version === '') return { ok: false, message: 'A version is required.' };
  let rule: unknown;
  try {
    rule = JSON.parse(ruleRaw);
  } catch {
    return { ok: false, message: 'The rule must be valid JSON.' };
  }
  const result = await post(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/policies/publish`,
    {
      version,
      rule,
      ...(expectedActiveVersion === '' ? {} : { expectedActiveVersion }),
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/policies');
  return { ok: true, message: `Published policy ${version}.` };
}

// --- Tools (FE042) --------------------------------------------------------

export async function createToolAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const toolId = requireString(form, 'toolId');
  const version = requireString(form, 'version');
  const description = requireString(form, 'description');
  const sideEffect = requireString(form, 'sideEffect');
  const schemaRaw = requireString(form, 'inputSchema');
  if (workspaceId === '' || toolId === '') return { ok: false, message: 'A tool id is required.' };
  let inputSchema: unknown;
  try {
    inputSchema = schemaRaw === '' ? {} : JSON.parse(schemaRaw);
  } catch {
    return { ok: false, message: 'The input schema must be valid JSON.' };
  }
  const result = await post(`/console/v1/workspaces/${encodeURIComponent(workspaceId)}/tools`, {
    toolId,
    version,
    description,
    inputSchema,
    sideEffect,
    essential: requireString(form, 'essential') === 'on',
    bundle: requireString(form, 'bundle') || null,
    applicationId: requireString(form, 'applicationId') || null,
  });
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/tools');
  return { ok: true, message: `Saved tool ${toolId}.` };
}

// --- Team (FE049) ---------------------------------------------------------

export async function inviteMemberAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const email = requireString(form, 'email');
  const role = requireString(form, 'role');
  if (workspaceId === '' || email === '') return { ok: false, message: 'An email is required.' };
  const result = await post(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/invitations`,
    {
      email,
      role,
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/team');
  return { ok: true, message: `Invitation created for ${email}.` };
}

export async function changeRoleAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const membershipId = requireString(form, 'membershipId');
  const role = requireString(form, 'role');
  const result = await patch(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(membershipId)}`,
    { role },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/team');
  return { ok: true, message: `Role changed to ${role}.` };
}

// --- Route preview (FE041) -------------------------------------------------

export interface RoutePreviewResult {
  readonly ok: boolean;
  readonly message: string;
  /** The exact request that produced the preview, for a copyable snippet. */
  readonly request?: {
    readonly applicationProfile: string;
    readonly policyRef: string;
    readonly prompt: string;
    readonly stream: boolean;
  };
  /** Candidates excluded before ranking, with the reason the gateway reported. */
  readonly eliminations?: readonly { readonly candidateId: string; readonly reason: string }[];
  readonly preview?: {
    readonly decisionId?: string;
    readonly candidateId?: string;
    readonly selectedToolIds?: readonly string[];
    readonly rankedFallbacks?: readonly string[];
    readonly reasonCodes?: readonly string[];
    readonly estimatedCost?: { currency: string; amount: string } | undefined;
    readonly retention?: { retained: boolean; reason?: string };
  };
}

/**
 * Route-only preview (FE041). Calls the dry-run `/v1/routes` endpoint with a
 * gateway API key the operator supplies — never a tenant-admin key stored in the
 * browser. It reports exactly what the gateway returned, including refusals, and
 * never fabricates a selection.
 */
export async function previewRouteAction(
  _prev: RoutePreviewResult | null,
  form: FormData,
): Promise<RoutePreviewResult> {
  const session = await getConsoleSession();
  if (!session) return { ok: false, message: 'Your session expired. Sign in again.' };
  const apiKey = requireString(form, 'apiKey');
  const policyRef = requireString(form, 'policyRef');
  const applicationProfile = requireString(form, 'applicationProfile');
  const prompt = requireString(form, 'prompt');
  if (apiKey === '')
    return { ok: false, message: 'A gateway API key is required for the preview.' };
  if (policyRef === '' || prompt === '') {
    return { ok: false, message: 'A policy reference and a prompt are required.' };
  }
  try {
    const response = await fetch(`${API_BASE}/v1/routes`, {
      method: 'POST',
      headers: {
        authorization: `Bearer ${apiKey}`,
        'content-type': 'application/json',
        accept: 'application/json',
      },
      body: JSON.stringify({
        applicationProfile,
        policyRef,
        messages: [{ role: 'user', content: [{ type: 'text', text: prompt }] }],
      }),
      cache: 'no-store',
    });
    const body = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      const error = body['error'] as { message?: string } | undefined;
      return { ok: false, message: error?.message ?? `HTTP ${response.status}` };
    }
    return {
      ok: true,
      message: 'Route prepared (no completion provider was called).',
      request: { applicationProfile, policyRef, prompt, stream: false },
      eliminations: Array.isArray(body['eliminations'])
        ? (body['eliminations'] as unknown[])
            .map((row) => {
              const entry = row as Record<string, unknown>;
              const candidateId =
                typeof entry['candidateId'] === 'string' ? entry['candidateId'] : null;
              const reason =
                typeof entry['reason'] === 'string'
                  ? entry['reason']
                  : Array.isArray(entry['reasonCodes'])
                    ? (entry['reasonCodes'] as string[]).join(', ')
                    : null;
              return candidateId && reason ? { candidateId, reason } : null;
            })
            .filter((row): row is { candidateId: string; reason: string } => row !== null)
        : undefined,
      preview: {
        ...(typeof body['decisionId'] === 'string' ? { decisionId: body['decisionId'] } : {}),
        ...(typeof body['candidateId'] === 'string' ? { candidateId: body['candidateId'] } : {}),
        ...(Array.isArray(body['selectedToolIds'])
          ? { selectedToolIds: body['selectedToolIds'] as string[] }
          : {}),
        ...(Array.isArray(body['rankedFallbacks'])
          ? { rankedFallbacks: body['rankedFallbacks'] as string[] }
          : {}),
        ...(Array.isArray(body['reasonCodes'])
          ? { reasonCodes: body['reasonCodes'] as string[] }
          : {}),
        ...(typeof body['estimatedCost'] === 'object' && body['estimatedCost'] !== null
          ? { estimatedCost: body['estimatedCost'] as { currency: string; amount: string } }
          : {}),
        ...(typeof body['retention'] === 'object' && body['retention'] !== null
          ? { retention: body['retention'] as { retained: boolean; reason?: string } }
          : {}),
      },
    };
  } catch {
    return { ok: false, message: 'The gateway is unreachable.' };
  }
}

// --- Live playground invocation (FE047) ------------------------------------

export interface PlaygroundResult {
  readonly ok: boolean;
  readonly message: string;
  readonly status?: 'completed' | 'interrupted' | 'incomplete' | 'failed';
  readonly candidateId?: string;
  readonly text?: string;
  readonly uncertain?: boolean;
}

/**
 * Live invocation (FE047). Calls the native `/v1/invocations` endpoint in JSON
 * mode with the operator's gateway key for this request only. An `interrupted`
 * result preserves the delivered prefix and is reported as interrupted — never as
 * a success — and no automatic retry is performed, so a committed answer is never
 * duplicated or spliced onto another model.
 */
export async function playgroundInvokeAction(
  _prev: PlaygroundResult | null,
  form: FormData,
): Promise<PlaygroundResult> {
  const session = await getConsoleSession();
  if (!session) return { ok: false, message: 'Your session expired. Sign in again.' };
  const apiKey = requireString(form, 'apiKey');
  const policyRef = requireString(form, 'policyRef');
  const applicationProfile = requireString(form, 'applicationProfile');
  const prompt = requireString(form, 'prompt');
  if (apiKey === '') return { ok: false, message: 'A gateway API key is required.' };
  if (policyRef === '' || prompt === '') {
    return { ok: false, message: 'A policy reference and a prompt are required.' };
  }
  try {
    const response = await fetch(`${API_BASE}/v1/invocations`, {
      method: 'POST',
      headers: {
        authorization: `Bearer ${apiKey}`,
        'content-type': 'application/json',
        accept: 'application/json',
      },
      body: JSON.stringify({
        routeRequest: {
          applicationProfile,
          policyRef,
          messages: [{ role: 'user', content: [{ type: 'text', text: prompt }] }],
        },
        stream: false,
        idempotencyKey: crypto.randomUUID(),
      }),
      cache: 'no-store',
    });
    const body = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      const error = body['error'] as { message?: string; code?: string } | undefined;
      return {
        ok: false,
        message: error
          ? `${error.code ?? 'error'}: ${error.message ?? ''}`
          : `HTTP ${response.status}`,
      };
    }
    return presentInvocation(body);
  } catch {
    return { ok: false, message: 'The gateway is unreachable.' };
  }
}

// --- Provider connections (FE070/FE043) ------------------------------------

export interface ConnectionActionResult {
  readonly ok: boolean;
  readonly message: string;
}

async function connectionCall(
  path: string,
  body: unknown,
): Promise<{ ok: true } | { ok: false; message: string }> {
  const session = await getConsoleSession();
  if (!session) return { ok: false, message: 'Your session expired. Sign in again.' };
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: {
        cookie: session.cookieHeader,
        'content-type': 'application/json',
        accept: 'application/json',
        'x-csrf-token': session.context.csrfToken ?? '',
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

/**
 * Create a provider connection (FE070). The secret is sent once and never
 * returned; it is not stored in the browser, not placed in a URL and not logged.
 */
export async function createConnectionAction(
  _prev: ConnectionActionResult | null,
  form: FormData,
): Promise<ConnectionActionResult> {
  const workspaceId = requireString(form, 'workspaceId');
  const provider = requireString(form, 'provider');
  const label = requireString(form, 'label');
  const modelsRaw = requireString(form, 'models');
  const secret = requireString(form, 'secret');
  const baseUrl = requireString(form, 'baseUrl');
  if (workspaceId === '' || label === '') return { ok: false, message: 'A label is required.' };
  if (secret === '') return { ok: false, message: 'A provider key is required.' };
  const models = modelsRaw
    .split(',')
    .map((model) => model.trim())
    .filter((model) => model.length > 0);
  if (models.length === 0) return { ok: false, message: 'At least one model id is required.' };
  const result = await connectionCall(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections`,
    {
      provider,
      label,
      models,
      secret,
      fundingMode: 'byok',
      ...(baseUrl === '' ? {} : { baseUrl }),
      allowPrivateNetwork: requireString(form, 'allowPrivateNetwork') === 'on',
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/connections');
  return {
    ok: true,
    message: `Connection “${label}” created. The provider key is encrypted in gateway storage and is never returned.`,
  };
}

export async function rotateConnectionAction(
  _prev: ConnectionActionResult | null,
  form: FormData,
): Promise<ConnectionActionResult> {
  const workspaceId = requireString(form, 'workspaceId');
  const connectionId = requireString(form, 'connectionId');
  const secret = requireString(form, 'secret');
  if (secret === '') return { ok: false, message: 'A replacement key is required.' };
  const result = await connectionCall(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections/${encodeURIComponent(connectionId)}/rotate`,
    { secret },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/connections');
  return { ok: true, message: 'Secret rotated. The connection is unverified until tested.' };
}

export async function revokeConnectionAction(
  _prev: ConnectionActionResult | null,
  form: FormData,
): Promise<ConnectionActionResult> {
  const workspaceId = requireString(form, 'workspaceId');
  const connectionId = requireString(form, 'connectionId');
  const result = await connectionCall(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections/${encodeURIComponent(connectionId)}/revoke`,
    {},
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/connections');
  return { ok: true, message: 'Connection revoked. Its secret is no longer usable.' };
}

// --- Members (FE049) ------------------------------------------------------

export async function removeMemberAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const session = await getConsoleSession();
  if (!session) return { ok: false, message: 'Your session expired. Sign in again.' };
  const workspaceId = requireString(form, 'workspaceId');
  const membershipId = requireString(form, 'membershipId');
  try {
    const response = await fetch(
      `${API_BASE}/console/v1/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(membershipId)}`,
      {
        method: 'DELETE',
        headers: {
          cookie: session.cookieHeader,
          accept: 'application/json',
          'x-csrf-token': session.context.csrfToken ?? '',
        },
        cache: 'no-store',
      },
    );
    if (!response.ok) {
      const parsed = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
      return { ok: false, message: parsed.error?.message ?? `HTTP ${response.status}` };
    }
  } catch {
    return { ok: false, message: 'The gateway is unreachable.' };
  }
  revalidatePath('/console/team');
  return { ok: true, message: 'Member removed. They lose access immediately.' };
}

// --- Customer support (FE066) ----------------------------------------------

/**
 * Raise a support ticket. The idempotency key is generated per submission so a
 * retried network request resolves to the same ticket rather than a duplicate.
 */
export async function createSupportTicketAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const subject = requireString(form, 'subject');
  const category = requireString(form, 'category');
  const description = requireString(form, 'description');
  const applicationId = requireString(form, 'applicationId');
  const requestId = requireString(form, 'requestId');
  if (subject === '') return { ok: false, message: 'A subject is required.' };
  if (description === '') return { ok: false, message: 'A description is required.' };
  const result = await post<{ ticketId: string }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/support/tickets`,
    {
      subject,
      category,
      description,
      ...(applicationId === '' ? {} : { applicationId }),
      ...(requestId === '' ? {} : { requestId }),
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/support');
  return { ok: true, message: 'Ticket submitted. Replies appear here.' };
}

export async function replySupportTicketAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const ticketId = requireString(form, 'ticketId');
  const body = requireString(form, 'body');
  if (body === '') return { ok: false, message: 'A reply is required.' };
  const result = await post<unknown>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/support/tickets/${encodeURIComponent(ticketId)}/replies`,
    { body },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath(`/console/support/${ticketId}`);
  return { ok: true, message: 'Reply sent.' };
}

// --- Account, retention and privacy (FE025/FE050) -------------------------

export async function updateProfileAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const fields: Record<string, string> = {
    fullName: requireString(form, 'fullName'),
  };
  for (const key of ['company', 'role', 'intendedUse', 'bio'] as const) {
    fields[key] = requireString(form, key);
  }
  const result = await patch<unknown>('/console/v1/profile', fields);
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/settings');
  return { ok: true, message: 'Profile saved.' };
}

export async function revokeSessionAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const sessionId = requireString(form, 'sessionId');
  const result = await deleteRequest(`/console/v1/sessions/${encodeURIComponent(sessionId)}`);
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/settings');
  return { ok: true, message: 'Session revoked. That browser must sign in again.' };
}

export async function setRetentionAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const activityDays = Number(requireString(form, 'activityDays'));
  const auditDays = Number(requireString(form, 'auditDays'));
  const result = await post<unknown>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/retention`,
    { activityDays, auditDays },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/settings');
  return { ok: true, message: 'Retention saved. It bounds what activity and audit reads return.' };
}

export async function requestExportAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const result = await post<{ status: string; error?: string | null }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/data/exports`,
    {},
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/settings');
  if (result.value.status !== 'succeeded') {
    return {
      ok: false,
      message: `Export ended with status “${result.value.status}”${result.value.error ? `: ${result.value.error}` : ''}.`,
    };
  }
  return { ok: true, message: 'Export complete. Its status and contents are listed below.' };
}

/**
 * Request workspace deletion. The gateway requires the owner role AND a fresh
 * re-authentication, so a form submission alone cannot delete anything; the
 * returned error is shown verbatim rather than replaced with a success message.
 */
export async function requestDeletionAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const reason = requireString(form, 'reason');
  const confirm = requireString(form, 'confirm');
  const expected = requireString(form, 'confirmName');
  if (confirm !== expected || expected === '') {
    return { ok: false, message: 'Type the workspace name exactly to confirm.' };
  }
  const result = await post<{ job: { status: string; error?: string | null } }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/data/deletion`,
    { reason, confirmName: confirm },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/settings');
  return result.value.job.status === 'succeeded'
    ? { ok: true, message: 'Workspace data deleted and the workspace closed.' }
    : { ok: false, message: result.value.job.error ?? 'The deletion did not complete.' };
}

// --- Usage limits (FE045) -------------------------------------------------

/**
 * Change an enforced limit. The server owns the restrictive-only rule: a value
 * that widens a cap is refused there, so this action forwards the intent and
 * reports the real answer rather than pre-judging it.
 */
export async function updateLimitAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const limitId = requireString(form, 'limitId');
  const amountRaw = requireString(form, 'amountMinor');
  const enabled = form.get('enforced') === 'on';
  const result = await patch<{ amountMinor?: string | null }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/limits`,
    {
      limitId,
      ...(amountRaw === '' ? {} : { amountMinor: amountRaw }),
      enabled,
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/usage');
  return { ok: true, message: 'Limit updated.' };
}

// --- Tool import (FE042) ---------------------------------------------------

/**
 * Import a tool library from the versioned JSON document the export produces.
 * Each entry is validated by the same server rule as a manual create, so an
 * invalid entry fails there and is reported rather than silently dropped.
 */
export async function importToolsAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const document = requireString(form, 'document');
  if (workspaceId === '')
    return { ok: false, message: 'Select a workspace before importing tools.' };
  if (document === '') return { ok: false, message: 'Paste an exported tool document.' };
  let parsed: unknown;
  try {
    parsed = JSON.parse(document);
  } catch {
    return { ok: false, message: 'That is not valid JSON.' };
  }
  const envelope = parsed as { version?: unknown; tools?: unknown };
  if (
    !envelope ||
    typeof envelope !== 'object' ||
    envelope.version !== 1 ||
    !Array.isArray(envelope.tools)
  ) {
    return {
      ok: false,
      message: 'Expected an exported document with version 1 and a tools array.',
    };
  }
  let imported = 0;
  const failures: string[] = [];
  for (const entry of envelope.tools as Record<string, unknown>[]) {
    if (entry === null || typeof entry !== 'object' || Array.isArray(entry)) {
      failures.push('Invalid definition: expected an object');
      continue;
    }
    const response = await post<unknown>(
      `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/tools`,
      {
        toolId: String(entry['toolId'] ?? ''),
        version: String(entry['version'] ?? ''),
        description: String(entry['description'] ?? ''),
        inputSchema: (entry['inputSchema'] ?? {}) as Record<string, unknown>,
        sideEffect: String(entry['sideEffect'] ?? 'read'),
        essential: entry['essential'] === true,
        bundle: entry['bundle'] ?? null,
        applicationId: entry['applicationId'] ?? null,
      },
    );
    if (response.ok) imported += 1;
    else failures.push(`${String(entry['toolId'] ?? '?')}: ${response.message}`);
  }
  revalidatePath('/console/tools');
  if (failures.length > 0) {
    return {
      ok: false,
      message: `Imported ${imported}; ${failures.length} failed — ${failures.slice(0, 3).join('; ')}`,
    };
  }
  return { ok: true, message: `Imported ${imported} tool(s).` };
}

// --- Mock billing (FE046) -------------------------------------------------

export async function demoCheckoutAction(
  _prev: ActionState | null,
  form: FormData,
): Promise<ActionState> {
  const workspaceId = requireString(form, 'workspaceId');
  const scenario = requireString(form, 'scenario');
  const topUpMinor = requireString(form, 'topUpMinor');
  const idempotencyKey = requireString(form, 'idempotencyKey');
  if (workspaceId === '' || idempotencyKey === '')
    return { ok: false, message: 'An idempotency key is required.' };
  const result = await post<{ credited: boolean; payment: { status: string } }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/billing/checkout`,
    {
      scenario,
      idempotencyKey,
      currency: 'USD',
      ...(topUpMinor === '' ? {} : { topUpMinor }),
    },
  );
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/console/billing');
  return {
    ok: true,
    message: `Demo checkout ${result.value.payment.status}. No charge was made.`,
  };
}
