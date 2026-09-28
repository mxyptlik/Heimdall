'use client';

import { useActionState, useState } from 'react';
import { previewRouteAction, type RoutePreviewResult } from '@/lib/console-actions';
import { routeCurl } from '@/lib/request-examples';
import { CodeBlock } from './code-block';
import { RequestExport } from './request-export';
import { RequestFields } from './request-fields';
import type { RequestSetup } from '@/lib/request-setup';

/**
 * Build a copyable snippet from exactly what the user asked for. The key is never
 * inlined: the snippet reads it from an environment variable, the same rule the
 * FE048 hub follows.
 */
function snippetFor(form: {
  applicationProfile: string;
  policyRef: string;
  prompt: string;
  stream: boolean;
}): string {
  return routeCurl(form);
}

/**
 * Route preview form (FE041). The gateway API key is a normal password-style
 * input for this request only: it is not persisted, not written to storage and
 * not placed in the URL. The result block renders exactly what the gateway
 * returned, including refusals.
 */
export function RoutePreviewForm({ setup }: { setup?: RequestSetup }) {
  const [request, setRequest] = useState({
    applicationProfile: 'coding-agent',
    policyRef: '',
    prompt: '',
  });
  const [state, formAction, pending] = useActionState<RoutePreviewResult | null, FormData>(
    previewRouteAction,
    null,
  );
  return (
    <section className="heimdall-card" aria-labelledby="preview-heading">
      <h2 id="preview-heading">Prepare a route</h2>
      <form action={formAction} className="heimdall-inline-form">
        <div className="heimdall-field">
          <label htmlFor="preview-key">Gateway API key (this request only)</label>
          <input
            id="preview-key"
            name="apiKey"
            type="password"
            autoComplete="off"
            spellCheck={false}
            required
          />
        </div>
        <RequestFields
          id="preview"
          setup={setup}
          profile={request.applicationProfile}
          policyRef={request.policyRef}
          prompt={request.prompt}
          disabled={pending}
          onChange={(fields) =>
            setRequest((previous) => ({
              applicationProfile: fields.profile ?? previous.applicationProfile,
              policyRef: fields.policyRef ?? previous.policyRef,
              prompt: fields.prompt ?? previous.prompt,
            }))
          }
        />
        <button type="submit" disabled={pending} aria-busy={pending || undefined}>
          {pending ? 'Preparing…' : 'Prepare route (dry run)'}
        </button>
      </form>
      <RequestExport request={request} mode="route" />
      {state ? (
        <div role={state.ok ? 'status' : 'alert'}>
          <p>{state.message}</p>
          {state.preview ? (
            <dl>
              <dt>Decision</dt>
              <dd>
                <code>{state.preview.decisionId ?? '—'}</code>
              </dd>
              <dt>Selected candidate</dt>
              <dd>
                <code>{state.preview.candidateId ?? '—'}</code>
              </dd>
              <dt>Selected tools</dt>
              <dd>
                {state.preview.selectedToolIds && state.preview.selectedToolIds.length > 0
                  ? state.preview.selectedToolIds.join(', ')
                  : 'none'}
              </dd>
              <dt>Ranked fallbacks</dt>
              <dd>
                {state.preview.rankedFallbacks && state.preview.rankedFallbacks.length > 0
                  ? state.preview.rankedFallbacks.join(', ')
                  : 'none'}
              </dd>
              <dt>Reasons</dt>
              <dd>
                {state.preview.reasonCodes && state.preview.reasonCodes.length > 0
                  ? state.preview.reasonCodes.join(', ')
                  : '—'}
              </dd>
              <dt>Estimated cost</dt>
              <dd>
                {state.preview.estimatedCost
                  ? `${state.preview.estimatedCost.amount} ${state.preview.estimatedCost.currency}`
                  : 'unknown'}
              </dd>
              <dt>Retention</dt>
              <dd>
                {state.preview.retention
                  ? `${state.preview.retention.retained ? 'retained' : 'not retained'}${state.preview.retention.reason ? ` (${state.preview.retention.reason})` : ''}`
                  : '—'}
              </dd>
            </dl>
          ) : null}
          {state.eliminations && state.eliminations.length > 0 ? (
            <>
              <h3>Why candidates were eliminated</h3>
              <table>
                <caption>Candidates excluded before ranking, with the reported reason</caption>
                <thead>
                  <tr>
                    <th scope="col">Candidate</th>
                    <th scope="col">Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {state.eliminations.map((row) => (
                    <tr key={row.candidateId}>
                      <td>
                        <code>{row.candidateId}</code>
                      </td>
                      <td>{row.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : null}
          {state.request ? (
            <>
              <h3>Reproduce this call</h3>
              <p>
                The snippet reads the key from an environment variable; no secret is embedded. It is
                the same request that produced this preview.
              </p>
              <CodeBlock code={snippetFor(state.request)} language="bash" />
            </>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
