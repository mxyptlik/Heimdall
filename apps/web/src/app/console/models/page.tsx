import Link from 'next/link';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Models', alternates: { canonical: '/console/models' } };

interface ModelView {
  readonly candidateId: string;
  readonly displayName: string;
  readonly provider: string | null;
  readonly availability: 'available' | 'unavailable' | 'unknown';
  readonly unavailableReasons?: readonly string[];
  readonly modalities?: Readonly<Record<string, string>>;
  readonly contextTokens: number | null;
  readonly price: {
    readonly currency: string;
    readonly unit: string;
    readonly inputPerMillion: string | null;
    readonly outputPerMillion: string | null;
    readonly effectiveAt: string | null;
    readonly evidence: string;
  } | null;
  readonly evidenceStatus: {
    readonly kinds: readonly string[];
    readonly observedAt: string | null;
    readonly stale: boolean;
    readonly unresolvedAlias: boolean;
  };
}

/**
 * Model browser (FE039). Tenant-safe projections only: unknown stays `—`, never
 * zero; prices carry currency, unit and effective date; evidence provenance and
 * freshness are shown rather than collapsed into one invented score; the catalog
 * status (live/stale/fixture/unavailable) is explicit.
 */
export default async function ModelsPage({
  searchParams,
}: {
  searchParams: Promise<{
    workspace?: string;
    availability?: string;
    provider?: string;
    compare?: string | string[];
  }>;
}) {
  const params = await searchParams;
  const page = await loadConsolePage<{
    models: readonly ModelView[];
    catalogStatus: string;
    revision: string | null;
  }>(params.workspace, async (ctx) => {
    const query = new URLSearchParams();
    if (params.availability) query.set('availability', params.availability);
    if (params.provider) query.set('provider', params.provider);
    const list = await consoleApi<{
      models: readonly ModelView[];
      catalogStatus?: string;
      revision?: string | null;
    }>(`/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/models?${query.toString()}`, {
      cookieHeader: ctx.cookieHeader,
    });
    return list.ok
      ? {
          ok: true,
          value: {
            models: list.value.models,
            catalogStatus: list.value.catalogStatus ?? 'unknown',
            revision: list.value.revision ?? null,
          },
        }
      : list;
  });
  if (page === null) redirect('/signin?returnTo=/console/models');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Models</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.message} (HTTP {page.error.status})
        </div>
      </ConsoleShell>
    );
  }

  const models = page.data?.models ?? [];
  // The comparison set is chosen by the caller and matched against the projection;
  // an id that is not visible under the policy is simply not compared.
  const compareIds =
    params.compare === undefined
      ? []
      : Array.isArray(params.compare)
        ? params.compare
        : [params.compare];
  const compared = models.filter((model) => compareIds.includes(model.candidateId));
  const status = page.data?.catalogStatus ?? 'unavailable';
  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Models</h1>
      <p className="heimdall-lede">
        Compare the candidates visible to your workspace. Provider declarations describe
        capabilities; measured evidence supports routing requirements. Public benchmark results add
        context and do not grant eligibility.
      </p>
      <p role="status">
        Catalog: <strong>{status}</strong>
        {page.data?.revision ? ` (revision ${page.data.revision})` : ''}
      </p>
      {models.length === 0 ? (
        <section className="heimdall-card">
          <h2>No candidates visible</h2>
          <p>
            A published catalog and your policy determine which candidates appear here. Check
            connections and readiness if you expected to see models.
          </p>
        </section>
      ) : (
        <table tabIndex={0}>
          <caption>Model candidates visible under your policy</caption>
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Provider</th>
              <th scope="col">Availability</th>
              <th scope="col">Context</th>
              <th scope="col">Reported price</th>
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model.candidateId}>
                <td>
                  <strong>{model.displayName}</strong>
                  <br />
                  <code>{model.candidateId}</code>
                  {model.evidenceStatus.unresolvedAlias ? ' (unresolved alias)' : ''}
                </td>
                <td>{model.provider ?? '—'}</td>
                <td>
                  {model.availability}
                  {model.unavailableReasons && model.unavailableReasons.length > 0
                    ? ` (${model.unavailableReasons.join(', ')})`
                    : ''}
                </td>
                <td>{model.contextTokens === null ? '—' : model.contextTokens.toLocaleString()}</td>
                <td>
                  {model.price
                    ? `in ${model.price.inputPerMillion ?? '—'} / out ${model.price.outputPerMillion ?? '—'} ${model.price.currency} (${model.price.unit})${
                        model.price.effectiveAt
                          ? ` (from ${model.price.effectiveAt.slice(0, 10)})`
                          : ''
                      }`
                    : '—'}
                </td>
                <td>
                  {model.evidenceStatus.kinds.join(', ')}
                  {model.evidenceStatus.stale ? ' — stale' : ''}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {models.length > 0 ? (
        <section className="heimdall-card" aria-labelledby="compare-heading">
          <h2 id="compare-heading">Compare</h2>
          <p>
            A side-by-side view of the same fields as the table above, for the models you choose.
            Comparing does not change routing: this is a read of the projection, and an unknown
            field stays unknown on both sides.
          </p>
          <form method="get">
            {page.activeWorkspaceId ? (
              <input type="hidden" name="workspace" value={page.activeWorkspaceId} />
            ) : null}
            <fieldset>
              <legend>Select models to compare</legend>
              {models.slice(0, 20).map((model) => (
                <label key={model.candidateId} htmlFor={`cmp-${model.candidateId}`}>
                  <input
                    id={`cmp-${model.candidateId}`}
                    type="checkbox"
                    name="compare"
                    value={model.candidateId}
                    defaultChecked={compareIds.includes(model.candidateId)}
                  />{' '}
                  {model.displayName}
                </label>
              ))}
            </fieldset>
            <button type="submit">Compare selected</button>
          </form>
          {compared.length > 0 ? (
            <table tabIndex={0}>
              <caption>Compared fields for {compared.length} model(s)</caption>
              <thead>
                <tr>
                  <th scope="col">Field</th>
                  {compared.map((model) => (
                    <th key={model.candidateId} scope="col">
                      {model.displayName}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">Provider</th>
                  {compared.map((model) => (
                    <td key={model.candidateId}>{model.provider ?? '—'}</td>
                  ))}
                </tr>
                <tr>
                  <th scope="row">Availability</th>
                  {compared.map((model) => (
                    <td key={model.candidateId}>
                      {model.availability}
                      {model.unavailableReasons && model.unavailableReasons.length > 0
                        ? ` (${model.unavailableReasons.join(', ')})`
                        : ''}
                    </td>
                  ))}
                </tr>
                <tr>
                  <th scope="row">Context tokens</th>
                  {compared.map((model) => (
                    <td key={model.candidateId}>
                      {model.contextTokens === null ? '—' : model.contextTokens.toLocaleString()}
                    </td>
                  ))}
                </tr>
                <tr>
                  <th scope="row">Input price / M</th>
                  {compared.map((model) => (
                    <td key={model.candidateId}>
                      {model.price
                        ? `${model.price.inputPerMillion ?? 'unknown'} ${model.price.currency} (${model.price.unit})`
                        : 'unknown'}
                    </td>
                  ))}
                </tr>
                <tr>
                  <th scope="row">Output price / M</th>
                  {compared.map((model) => (
                    <td key={model.candidateId}>
                      {model.price
                        ? `${model.price.outputPerMillion ?? 'unknown'} ${model.price.currency} (${model.price.unit})`
                        : 'unknown'}
                    </td>
                  ))}
                </tr>
                <tr>
                  <th scope="row">Evidence</th>
                  {compared.map((model) => (
                    <td key={model.candidateId}>
                      {model.evidenceStatus.kinds.join(', ') || '—'}
                      {model.evidenceStatus.stale ? ' — stale' : ''}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          ) : (
            <p role="status">Select at least one model to compare.</p>
          )}
        </section>
      ) : null}

      <p className="heimdall-notice" role="status">
        Unknown values are shown as <code>—</code>, never as zero. A declared capability, a price
        snapshot and a measured result are different evidence types and are never collapsed into one
        score. <Link href="/docs/concepts/routing">How routing uses these</Link>.
      </p>
    </ConsoleShell>
  );
}
