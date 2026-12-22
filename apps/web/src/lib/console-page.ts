import { getConsoleSession, consoleApi } from './console-session';

export interface ConsoleWorkspace {
  readonly workspaceId: string;
  readonly name: string;
  readonly role: string;
  readonly status?: string;
  readonly memberCount?: number;
  readonly applicationCount?: number;
}

export interface ConsolePageData<T> {
  readonly workspaces: readonly ConsoleWorkspace[];
  readonly activeWorkspaceId: string | null;
  readonly accountLabel: string;
  readonly data: T;
}

/**
 * Load one console page's data (FE035 pattern). Resolves the session, selects
 * the active workspace (explicit `?workspace=` wins only when the session
 * actually contains it — a client cannot request another tenant), and fetches the
 * resource through the session adapter. Returns `null` when unauthenticated so
 * the caller can redirect.
 */
export async function loadConsolePage<T>(
  requestedWorkspaceId: string | undefined,
  load: (ctx: {
    workspaceId: string;
    cookieHeader: string;
    csrfToken: string;
  }) => Promise<{ ok: true; value: T } | { ok: false; status: number; message: string }>,
): Promise<
  | ConsolePageData<T>
  | (Omit<ConsolePageData<T>, 'data'> & { error: { status: number; message: string } })
  | null
> {
  const session = await getConsoleSession();
  if (!session) return null;
  const workspaces = session.context.workspaces as readonly ConsoleWorkspace[];
  const requested =
    requestedWorkspaceId && workspaces.some((w) => w.workspaceId === requestedWorkspaceId)
      ? requestedWorkspaceId
      : undefined;
  const activeWorkspaceId: string | null = requested ?? workspaces[0]?.workspaceId ?? null;
  if (activeWorkspaceId === null) {
    // Nothing to fetch: the caller renders the create-workspace empty state.
    return {
      workspaces,
      activeWorkspaceId: null,
      accountLabel: session.context.displayName ?? session.context.email,
      data: undefined as T,
    };
  }
  const loaded = await load({
    workspaceId: activeWorkspaceId,
    cookieHeader: session.cookieHeader,
    csrfToken: session.context.csrfToken ?? '',
  });
  if (!loaded.ok)
    return {
      workspaces,
      activeWorkspaceId,
      accountLabel: session.context.displayName ?? session.context.email,
      error: { status: loaded.status, message: loaded.message },
    };
  return {
    workspaces,
    activeWorkspaceId,
    accountLabel: session.context.displayName ?? session.context.email,
    data: loaded.value,
  };
}

export { consoleApi };
