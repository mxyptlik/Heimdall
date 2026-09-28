import { redirect } from 'next/navigation';
import Link from 'next/link';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import { createToolAction, importToolsAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Tools', alternates: { canonical: '/console/tools' } };

interface StoredTool {
  readonly toolId: string;
  readonly version: string;
  readonly description: string;
  readonly inputSchema: Record<string, unknown>;
  readonly sideEffect: string;
  readonly essential: boolean;
  readonly bundle: string | null;
  readonly applicationId: string | null;
  readonly createdAt: string;
}

/**
 * Tool library (FE042). Definitions only: Heimdall selects tools and never
 * executes them — the caller stays the executor. Descriptions are rendered as
 * text, never as markup, so a tool definition cannot inject anything into the
 * console.
 */
export default async function ToolsPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string; application?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<readonly StoredTool[]>(params.workspace, async (ctx) => {
    const query = params.application
      ? `?applicationId=${encodeURIComponent(params.application)}`
      : '';
    const list = await consoleApi<{ tools: readonly StoredTool[] }>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/tools${query}`,
      { cookieHeader: ctx.cookieHeader },
    );
    return list.ok ? { ok: true, value: list.value.tools } : list;
  });
  if (page === null) redirect('/signin?returnTo=/console/tools');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Tools</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const tools = page.data ?? [];
  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Tools</h1>
      <p className="heimdall-lede">
        Heimdall selects which tools a request may see. Your application executes them — the gateway
        never runs a tool, and saving a definition grants no execution permission.
      </p>
      {page.activeWorkspaceId === null ? (
        <section className="heimdall-card">
          <h2>Start with a workspace</h2>
          <p>
            Tool definitions belong to a workspace. Create one before adding or importing tools.
          </p>
          <Link className="heimdall-button" href="/console">
            Create a workspace
          </Link>
        </section>
      ) : (
        <>
          {tools.length === 0 ? (
            <section className="heimdall-card">
              <h2>No saved tools</h2>
              <p>
                A tool definition is metadata: id, description, a bounded input schema, a
                side-effect class and optional bundle. Saving one does not authorize execution.
              </p>
            </section>
          ) : (
            <table tabIndex={0}>
              <caption>Saved tool definitions</caption>
              <thead>
                <tr>
                  <th scope="col">Tool</th>
                  <th scope="col">Version</th>
                  <th scope="col">Side effect</th>
                  <th scope="col">Essential</th>
                  <th scope="col">Bundle</th>
                  <th scope="col">Description</th>
                </tr>
              </thead>
              <tbody>
                {tools.map((tool) => (
                  <tr key={`${tool.toolId}@${tool.version}`}>
                    <td>
                      <code>{tool.toolId}</code>
                    </td>
                    <td>{tool.version}</td>
                    <td>{tool.sideEffect}</td>
                    <td>{tool.essential ? 'yes' : 'no'}</td>
                    <td>{tool.bundle ?? '—'}</td>
                    {/* Rendered as text; React escapes by default, so no markup injection. */}
                    <td>{tool.description}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <section className="heimdall-card" aria-labelledby="tool-transfer">
            <h2 id="tool-transfer">Import and export</h2>
            <p>
              Export produces a versioned JSON document of exactly the definitions shown above.
              Import preserves its schema, bundle and application scope. Referenced applications
              must exist in the destination workspace. Entries are saved independently: a partial
              import keeps successful entries and reports failures. Existing tool versions can
              conflict; this is not an atomic replace or rollback operation.
            </p>
            <label htmlFor="tool-export">Export (copy or save)</label>
            <textarea
              id="tool-export"
              readOnly
              rows={8}
              spellCheck={false}
              value={JSON.stringify(
                {
                  version: 1,
                  exportedAt: new Date().toISOString().slice(0, 10),
                  tools: (page.data ?? []).map((tool) => ({
                    toolId: tool.toolId,
                    version: tool.version,
                    description: tool.description,
                    // Included so the export round-trips losslessly through import.
                    inputSchema: tool.inputSchema,
                    sideEffect: tool.sideEffect,
                    essential: tool.essential,
                    bundle: tool.bundle,
                    applicationId: tool.applicationId,
                  })),
                },
                null,
                2,
              )}
            />
            <ActionForm
              action={importToolsAction}
              fields={{ workspaceId: page.activeWorkspaceId }}
              submitLabel="Import definitions"
            >
              <div className="heimdall-field">
                <label htmlFor="tool-import">Paste an exported document</label>
                <textarea id="tool-import" name="document" rows={6} spellCheck={false} />
              </div>
            </ActionForm>
            <p>
              Oversized or too-deeply-nested schemas are rejected by the server, not silently
              truncated.
            </p>
          </section>

          <section className="heimdall-card" aria-labelledby="create-tool">
            <h2 id="create-tool">Add a definition</h2>
            <ActionForm
              action={createToolAction}
              fields={{ workspaceId: page.activeWorkspaceId }}
              submitLabel="Save definition"
            >
              <div className="heimdall-field">
                <label htmlFor="tool-id">Tool id</label>
                <input id="tool-id" name="toolId" required maxLength={128} />
              </div>
              <div className="heimdall-field">
                <label htmlFor="tool-version">Version</label>
                <input id="tool-version" name="version" required defaultValue="v1" maxLength={64} />
              </div>
              <div className="heimdall-field">
                <label htmlFor="tool-side">Side effect</label>
                <select id="tool-side" name="sideEffect" defaultValue="read">
                  <option value="read">read</option>
                  <option value="write">write</option>
                  <option value="external">external</option>
                </select>
              </div>
              <div className="heimdall-field">
                <label htmlFor="tool-description">Description</label>
                <textarea
                  id="tool-description"
                  name="description"
                  required
                  rows={3}
                  maxLength={4000}
                />
              </div>
              <div className="heimdall-field">
                <label htmlFor="tool-schema">Input schema (JSON)</label>
                <textarea id="tool-schema" name="inputSchema" rows={5} defaultValue="{}" />
              </div>
              <div className="heimdall-field">
                <label htmlFor="tool-bundle">Bundle (optional)</label>
                <input id="tool-bundle" name="bundle" maxLength={128} />
              </div>
              <div className="heimdall-field">
                <label htmlFor="tool-app">Application ID (optional)</label>
                <input
                  id="tool-app"
                  name="applicationId"
                  maxLength={128}
                  defaultValue={params.application ?? ''}
                />
              </div>
              <div className="heimdall-field">
                <label htmlFor="tool-essential">
                  <input id="tool-essential" name="essential" type="checkbox" /> Essential
                </label>
              </div>
            </ActionForm>
            <p>
              Definitions are metadata only. Saving one does not authorize execution — your
              application executes tools, and Heimdall only decides which it may see.
            </p>
          </section>
        </>
      )}
    </ConsoleShell>
  );
}
