import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { ActionForm } from '@/components/action-form';
import {
  createConnectionAction,
  revokeConnectionAction,
  rotateConnectionAction,
} from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Connections', alternates: { canonical: '/console/connections' } };

interface ReadinessComponent {
  readonly id: string;
  readonly state: 'ready' | 'not_ready' | 'unknown';
  readonly reasons: readonly string[];
  readonly requiresOperatorAction: boolean;
}

interface Readiness {
  readonly status: 'ready' | 'not_ready' | 'unknown';
  readonly inferenceReady: boolean;
  readonly accountReady: boolean;
  readonly checkedAt: string;
  readonly components: readonly ReadinessComponent[];
}

const COMPONENT_LABEL: Record<string, string> = {
  catalog: 'Catalog snapshot',
  model_evidence: 'Measured model evidence',
  completion_provider: 'Completion provider',
  workspace_connection: 'Workspace provider connection',
  classifier: 'Semantic classifier',
};

/**
 * Connection readiness (FE043). Reports exactly which components are configured
 * from real probes. A missing provider or evidence is `not_ready`; the page never
 * says ready without it. No credential or internal host is shown — the projection
 * carries ids, states and reasons only.
 */
export default async function ConnectionsPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<Readiness>(params.workspace, async (ctx) => {
    const readiness = await consoleApi<Readiness>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/readiness`,
      { cookieHeader: ctx.cookieHeader },
    );
    return readiness;
  });
  if (page === null) redirect('/signin?returnTo=/console/connections');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Connections</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const readiness = page.data;
  if (!readiness) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={null}
        accountLabel={page.accountLabel}
      >
        <h1>Connections and readiness</h1>
        <p>Create a workspace before connecting a provider.</p>
        <a href="/console">Create your workspace</a>
      </ConsoleShell>
    );
  }
  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Connections and readiness</h1>
      <p role="status">
        Account: <strong>{readiness.accountReady ? 'ready' : 'not ready'}</strong> · Inference:{' '}
        <strong>{readiness.inferenceReady ? 'ready' : 'not ready'}</strong> · Checked{' '}
        {new Date(readiness.checkedAt).toISOString().replace('T', ' ').slice(0, 19)}
      </p>
      <table tabIndex={0}>
        <caption>Component readiness</caption>
        <thead>
          <tr>
            <th scope="col">Component</th>
            <th scope="col">State</th>
            <th scope="col">Reason</th>
            <th scope="col">Action</th>
          </tr>
        </thead>
        <tbody>
          {readiness.components.map((component) => (
            <tr key={component.id}>
              <td>{COMPONENT_LABEL[component.id] ?? component.id}</td>
              <td>{component.state}</td>
              <td>{component.reasons.length === 0 ? '—' : component.reasons.join('; ')}</td>
              <td>
                {component.requiresOperatorAction ? 'operator / self-host' : 'in this workspace'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="heimdall-notice" role="status">
        A customer connects their own provider key (BYOK) — the secret is write-only and never
        returned. Until a connection and measured evidence exist, inference is correctly reported as
        not ready.
      </p>
      <ConnectionManager workspaceId={page.activeWorkspaceId} />
    </ConsoleShell>
  );
}

interface ConnectionRow {
  readonly connectionId: string;
  readonly provider: string;
  readonly label: string;
  readonly models: readonly string[];
  readonly status: string;
  readonly fundingMode: string;
  readonly secretVersion: number;
  readonly baseUrl: string | null;
}

/**
 * Connection management (FE070/FE043): create, rotate and revoke. The secret is a
 * one-way input — it is sent to the gateway, never stored, never displayed and
 * never placed in a URL.
 */
async function ConnectionManager({ workspaceId }: { workspaceId: string | null }) {
  if (workspaceId === null) return null;
  const { getConsoleSession } = await import('@/lib/console-session');
  const session = await getConsoleSession();
  if (!session) return null;
  const list = await consoleApi<{ connections: readonly ConnectionRow[] }>(
    `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections`,
    { cookieHeader: session.cookieHeader },
  );
  if (!list.ok)
    return (
      <section className="heimdall-card">
        <h2>Your connections</h2>
        <p role="alert">
          Connections could not be loaded: {list.message}. Reload this page to try again.
        </p>
      </section>
    );
  const connections = list.value.connections;

  return (
    <>
      <section className="heimdall-card" aria-labelledby="existing-connections">
        <h2 id="existing-connections">Your connections</h2>
        {connections.length === 0 ? (
          <p role="status">No provider connections yet.</p>
        ) : (
          <table tabIndex={0}>
            <caption>Provider connections (secrets never shown)</caption>
            <thead>
              <tr>
                <th scope="col">Label</th>
                <th scope="col">Provider</th>
                <th scope="col">Models</th>
                <th scope="col">Status</th>
                <th scope="col">Secret version</th>
                <th scope="col">Rotate</th>
                <th scope="col">Revoke</th>
              </tr>
            </thead>
            <tbody>
              {connections.map((connection) => (
                <tr key={connection.connectionId}>
                  <td>{connection.label}</td>
                  <td>{connection.provider}</td>
                  <td>{connection.models.join(', ')}</td>
                  <td>{connection.status}</td>
                  <td>{connection.secretVersion}</td>
                  <td>
                    {connection.status === 'revoked' ? (
                      '—'
                    ) : (
                      <ActionForm
                        action={rotateConnectionAction}
                        fields={{ workspaceId, connectionId: connection.connectionId }}
                        submitLabel="Rotate"
                      >
                        <div className="heimdall-field">
                          <label htmlFor={`rotate-${connection.connectionId}`}>New key</label>
                          <input
                            id={`rotate-${connection.connectionId}`}
                            name="secret"
                            type="password"
                            autoComplete="off"
                            required
                          />
                        </div>
                      </ActionForm>
                    )}
                  </td>
                  <td>
                    {connection.status === 'revoked' ? (
                      '—'
                    ) : (
                      <ActionForm
                        action={revokeConnectionAction}
                        fields={{ workspaceId, connectionId: connection.connectionId }}
                        submitLabel="Revoke"
                      />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="heimdall-card" aria-labelledby="add-connection">
        <h2 id="add-connection">Add a connection</h2>
        <ActionForm action={createConnectionAction} fields={{ workspaceId }} submitLabel="Connect">
          <div className="heimdall-field">
            <label htmlFor="conn-provider">Provider</label>
            <select id="conn-provider" name="provider" defaultValue="openrouter">
              <option value="openrouter">OpenRouter</option>
              <option value="openai">OpenAI (native)</option>
              <option value="anthropic">Anthropic (native)</option>
              <option value="openai-compatible">OpenAI-compatible endpoint</option>
            </select>
          </div>
          <div className="heimdall-field">
            <label htmlFor="conn-label">Label</label>
            <input id="conn-label" name="label" required maxLength={200} />
          </div>
          <div className="heimdall-field">
            <label htmlFor="conn-models">Model ids (comma separated)</label>
            <input id="conn-models" name="models" required maxLength={400} />
          </div>
          <div className="heimdall-field">
            <label htmlFor="conn-secret">Provider key (write-only)</label>
            <input
              id="conn-secret"
              name="secret"
              type="password"
              autoComplete="off"
              spellCheck={false}
              required
            />
          </div>
          <div className="heimdall-field">
            <label htmlFor="conn-base">Base URL (compatible endpoints only)</label>
            <input id="conn-base" name="baseUrl" maxLength={400} />
          </div>
          <div className="heimdall-field">
            <label htmlFor="conn-private">
              <input id="conn-private" name="allowPrivateNetwork" type="checkbox" /> This is an
              explicitly approved private-network self-host endpoint
            </label>
          </div>
        </ActionForm>
        <p>
          A hosted endpoint may not target loopback, private, link-local or metadata addresses. A
          private-network endpoint requires the explicit checkbox above.
        </p>
      </section>
    </>
  );
}
