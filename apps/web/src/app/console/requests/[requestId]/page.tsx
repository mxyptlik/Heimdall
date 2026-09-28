import Link from 'next/link';
import { costMinorLabel } from '@/lib/cost-label';
import { redirect } from 'next/navigation';
import { ConsoleShell } from '@/components/console-shell';
import { consoleApi, loadConsolePage } from '@/lib/console-page';

export const metadata = { title: 'Request', alternates: { canonical: '/console/requests' } };

interface Attempt {
  readonly attemptId: string;
  readonly candidateId: string;
  readonly status: string;
  readonly startedAt: string;
  readonly certainty: 'not_started' | 'possibly_started' | 'completed';
}

interface ActivityDetail {
  readonly item: {
    readonly requestId: string;
    readonly status: string;
    readonly selectedCandidateId: string | null;
    readonly actualCandidateId: string | null;
    readonly fallbackUsed: boolean;
    readonly startedAt: string;
    readonly finishedAt: string | null;
    readonly durationMs: number | null;
    readonly selectedToolIds: readonly string[];
    readonly policyVersion: string | null;
    readonly catalogRevision: string | null;
  };
  readonly attempts: readonly Attempt[];
  readonly reasonCodes: readonly string[];
  readonly costCertainty: string | null;
  readonly currency: string | null;
  readonly estimatedCostMinor: string | null;
  readonly confirmedCostMinor: string | null;
}

/**
 * Request detail (FE044). Shows the attempt timeline with each attempt's
 * certainty, plus the decision metadata. It carries no prompt or completion
 * content: the activity projection is metadata-only by design, and the page says
 * so rather than implying the message history lives here.
 */
export default async function RequestDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ requestId: string }>;
  searchParams: Promise<{
    workspace?: string;
    status?: string;
    applicationId?: string;
    cursor?: string;
  }>;
}) {
  const { requestId } = await params;
  const query = await searchParams;
  const page = await loadConsolePage<ActivityDetail>(query.workspace, async (ctx) => {
    const detail = await consoleApi<ActivityDetail>(
      `/console/v1/workspaces/${encodeURIComponent(ctx.workspaceId)}/activity/${encodeURIComponent(requestId)}`,
      { cookieHeader: ctx.cookieHeader },
    );
    return detail.ok ? { ok: true, value: detail.value } : detail;
  });
  if (page === null) redirect('/signin?returnTo=/console/requests');
  if ('error' in page) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Request</h1>
        <div className="heimdall-notice" role="alert">
          {page.error.status === 404
            ? 'This request does not exist, or it is not visible to your account.'
            : page.error.message}
        </div>
      </ConsoleShell>
    );
  }

  const detail = page.data;
  if (!detail) {
    return (
      <ConsoleShell
        workspaces={page.workspaces}
        activeWorkspaceId={page.activeWorkspaceId}
        accountLabel={page.accountLabel}
        recovery
      >
        <h1>Request</h1>
        <p role="status">No request loaded.</p>
      </ConsoleShell>
    );
  }

  // Cost certainty is shown as its own labelled value; `uncertain` is never folded
  // into a confirmed figure.
  const costLabel =
    detail.confirmedCostMinor !== null
      ? `confirmed ${costMinorLabel(detail.confirmedCostMinor, detail.currency)}${detail.costCertainty === 'uncertain' ? '; further cost uncertain' : ''}`
      : detail.costCertainty === 'uncertain'
        ? 'uncertain — may have been charged'
        : detail.estimatedCostMinor !== null
          ? `estimated ${costMinorLabel(detail.estimatedCostMinor, detail.currency)}`
          : 'unknown';

  return (
    <ConsoleShell
      workspaces={page.workspaces}
      activeWorkspaceId={page.activeWorkspaceId}
      accountLabel={page.accountLabel}
    >
      <h1>Request {detail.item.requestId}</h1>
      <p className="heimdall-lede">
        {detail.item.status} · selected {detail.item.selectedCandidateId ?? '—'} · actual{' '}
        {detail.item.actualCandidateId ?? '—'}
        {detail.item.fallbackUsed ? ' · fallback used' : ''}
      </p>

      <section className="heimdall-card" aria-labelledby="summary">
        <h2 id="summary">Decision</h2>
        <dl>
          <dt>Started</dt>
          <dd>{new Date(detail.item.startedAt).toISOString().replace('T', ' ').slice(0, 19)}</dd>
          <dt>Duration</dt>
          <dd>{detail.item.durationMs === null ? '—' : `${detail.item.durationMs} ms`}</dd>
          <dt>Policy version</dt>
          <dd>{detail.item.policyVersion ?? '—'}</dd>
          <dt>Catalog revision</dt>
          <dd>{detail.item.catalogRevision ?? '—'}</dd>
          <dt>Tools exposed</dt>
          <dd>
            {detail.item.selectedToolIds.length > 0
              ? detail.item.selectedToolIds.join(', ')
              : 'none'}
          </dd>
          <dt>Reasons</dt>
          <dd>{detail.reasonCodes.length > 0 ? detail.reasonCodes.join(', ') : '—'}</dd>
          <dt>Cost</dt>
          <dd>{costLabel}</dd>
        </dl>
        <p className="heimdall-notice" role="note">
          This record is metadata only. Prompts, completions and tool payloads are not stored in the
          activity projection and are not shown here.
        </p>
      </section>

      <section className="heimdall-card" aria-labelledby="attempts">
        <h2 id="attempts">Attempts</h2>
        {detail.attempts.length === 0 ? (
          <p role="status">No attempts recorded for this request.</p>
        ) : (
          <ol className="heimdall-thread">
            {detail.attempts.map((attempt) => (
              <li key={attempt.attemptId}>
                <p className="heimdall-thread-meta">
                  {attempt.status} · {attempt.candidateId} · certainty {attempt.certainty}
                </p>
                <p>{new Date(attempt.startedAt).toISOString().replace('T', ' ').slice(0, 19)}</p>
              </li>
            ))}
          </ol>
        )}
        <p>
          Certainty tells you whether an attempt could have been charged: <code>not_started</code>{' '}
          was never dispatched, <code>possibly_started</code> may have been, and{' '}
          <code>completed</code> finished.
        </p>
      </section>

      <p>
        <Link
          href={`/console/requests?${new URLSearchParams({
            ...(page.activeWorkspaceId ? { workspace: page.activeWorkspaceId } : {}),
            ...(query.status ? { status: query.status } : {}),
            ...(query.applicationId ? { applicationId: query.applicationId } : {}),
            ...(query.cursor ? { cursor: query.cursor } : {}),
          })}`}
        >
          All activity
        </Link>
      </p>
    </ConsoleShell>
  );
}
