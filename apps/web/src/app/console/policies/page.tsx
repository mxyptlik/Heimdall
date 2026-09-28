import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { PolicyRuleEditor } from '@/components/policy-rule-editor';
import { ActionForm } from '@/components/action-form';
import { publishPolicyAction } from '@/lib/console-actions';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Policies', alternates: { canonical: '/console/policies' } };

/**
 * A field-by-field comparison of two policy rules. Values are rendered as compact
 * JSON so a nested object is visible; a field absent from one side is shown as an
 * em dash rather than as "undefined" or a silent omission.
 */
function diffFields(
  before: unknown,
  after: unknown,
): { field: string; before: string; after: string }[] {
  const a = (before ?? {}) as Record<string, unknown>;
  const b = (after ?? {}) as Record<string, unknown>;
  const fields = [...new Set([...Object.keys(a), ...Object.keys(b)])].sort();
  const render = (value: unknown): string =>
    value === undefined ? '—' : typeof value === 'string' ? value : JSON.stringify(value);
  const rows: { field: string; before: string; after: string }[] = [];
  for (const field of fields) {
    const left = render(a[field]);
    const right = render(b[field]);
    if (left !== right) rows.push({ field, before: left, after: right });
  }
  return rows;
}

interface PolicyVersion {
  readonly version: string;
  readonly active: boolean;
  readonly rule: unknown;
  readonly createdAt: string;
}

/**
 * Policy version history (FE040). Read surface: lists immutable versions with the
 * active one marked and shows the exact stored rule. A policy is restrictive-only
 * — a workspace may narrow the platform baseline, never widen it — and the server
 * enforces that on publish. Publishing and comparison use the stored immutable rule; no rollback is implied.
 */
export default async function PoliciesPage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string; version?: string; compare?: string }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<{
    versions: readonly PolicyVersion[];
    activeVersion: string | null;
  }>(params.workspace, async (ctx) => {
    const list = await consoleApi<{
      versions: readonly PolicyVersion[];
      activeVersion: string | null;
    }>(`/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/policies`, {
      cookieHeader: ctx.cookieHeader,
    });
    return list.ok
      ? {
          ok: true,
          value: { versions: list.value.versions, activeVersion: list.value.activeVersion },
        }
      : list;
  });
  if (page === null) redirect('/signin?returnTo=/console/policies');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Policies</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const versions = page.data?.versions ?? [];
  const selected =
    params.version && versions.some((v) => v.version === params.version)
      ? params.version
      : (page.data?.activeVersion ?? versions[0]?.version);
  const selectedVersion = versions.find((v) => v.version === selected);
  const comparison = versions.find((v) => v.version === params.compare);
  const changes =
    comparison && selectedVersion ? diffFields(comparison.rule, selectedVersion.rule) : [];

  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Policies</h1>
      {versions.length === 0 ? (
        <section className="heimdall-card">
          <h2>No policy version published</h2>
          <p>
            Routing requires a published policy. A version is immutable once published, and a
            workspace rule may only narrow the platform baseline.
          </p>
        </section>
      ) : (
        <>
          <section className="heimdall-card" aria-labelledby="versions-heading">
            <h2 id="versions-heading">Version history</h2>
            <p role="status">
              Active version: <strong>{page.data?.activeVersion ?? 'none'}</strong>
            </p>
            <table tabIndex={0}>
              <caption>Immutable policy versions, newest first</caption>
              <thead>
                <tr>
                  <th scope="col">Version</th>
                  <th scope="col">Active</th>
                  <th scope="col">Published</th>
                </tr>
              </thead>
              <tbody>
                {versions.map((version) => (
                  <tr key={version.version}>
                    <td>
                      <a
                        href={`?workspace=${encodeURIComponent(page.activeWorkspaceId ?? '')}&version=${encodeURIComponent(version.version)}`}
                      >
                        {version.version}
                      </a>
                    </td>
                    <td>{version.active ? 'yes' : 'no'}</td>
                    <td>{new Date(version.createdAt).toISOString().slice(0, 10)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          {selectedVersion ? (
            <section className="heimdall-card" aria-labelledby="rule-heading">
              <h2 id="rule-heading">Rule: {selectedVersion.version}</h2>
              <pre tabIndex={0}>
                <code>{JSON.stringify(selectedVersion.rule, null, 2)}</code>
              </pre>
            </section>
          ) : null}
          <p className="heimdall-notice" role="status">
            A workspace rule may only narrow the platform baseline, never widen it — the server
            rejects a widening rule and writes nothing. Publishing a new version never rewrites an
            old one.
          </p>
        </>
      )}

      {selectedVersion && versions.length > 1 ? (
        <section className="heimdall-card" aria-labelledby="policy-comparison">
          <h2 id="policy-comparison">Compare policy versions</h2>
          <form method="get" className="heimdall-inline-form">
            <input type="hidden" name="workspace" value={page.activeWorkspaceId ?? ''} />
            <input type="hidden" name="version" value={selectedVersion.version} />
            <label htmlFor="compare-policy">Compare against</label>
            <select id="compare-policy" name="compare" defaultValue={params.compare ?? ''}>
              <option value="">Select a version</option>
              {versions
                .filter((v) => v.version !== selectedVersion.version)
                .map((v) => (
                  <option key={v.version} value={v.version}>
                    {v.version}
                  </option>
                ))}
            </select>
            <button type="submit">Compare rules</button>
          </form>
          {comparison ? (
            changes.length ? (
              <table tabIndex={0}>
                <caption>
                  Changes from {comparison.version} to {selectedVersion.version}
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Field</th>
                    <th scope="col">Before</th>
                    <th scope="col">After</th>
                  </tr>
                </thead>
                <tbody>
                  {changes.map((row) => (
                    <tr key={row.field}>
                      <th scope="row">{row.field}</th>
                      <td>
                        <code>{row.before}</code>
                      </td>
                      <td>
                        <code>{row.after}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p role="status">These versions have the same rule values.</p>
            )
          ) : null}
          <p>
            Comparison displays stored rule values. It does not activate a version or change an
            application's binding.
          </p>
        </section>
      ) : null}
      {page.activeWorkspaceId ? (
        <>
          <section className="heimdall-card" aria-labelledby="publish-policy">
            <h2 id="publish-policy">Publish a version</h2>
            <ActionForm
              action={publishPolicyAction}
              fields={{
                workspaceId: page.activeWorkspaceId,
                expectedActiveVersion: page.data?.activeVersion ?? '',
              }}
              submitLabel="Publish"
            >
              <div className="heimdall-field">
                <label htmlFor="policy-version">Version</label>
                <input
                  id="policy-version"
                  name="version"
                  required
                  maxLength={128}
                  pattern="[A-Za-z0-9._-]+"
                />
              </div>
              <PolicyRuleEditor initialRule={selectedVersion?.rule} />
            </ActionForm>
            <p>
              The publish carries the currently active version as a precondition: if someone else
              published first, the save is refused as a stale revision instead of overwriting
              theirs.
            </p>
          </section>
        </>
      ) : (
        <p>
          <a href="/console">Create a workspace to publish a policy.</a>
        </p>
      )}
    </ConsoleShell>
  );
}
