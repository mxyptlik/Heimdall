import Link from 'next/link';
import type { RequestSetup } from '@/lib/request-setup';

export function RequestSetupStatus({
  setup,
  workspaceId,
}: {
  setup: RequestSetup;
  workspaceId: string;
}) {
  const query = `?workspace=${encodeURIComponent(workspaceId)}`;
  return (
    <section className="heimdall-request-readiness" aria-labelledby="request-readiness">
      <h2 id="request-readiness">Before you run</h2>
      <p>
        {setup.readiness?.inferenceReady
          ? 'Workspace configuration is ready. Each request still has to pass its policy, authorization and budget checks.'
          : setup.readiness
            ? 'Live inference is not ready for this workspace. Resolve the reported prerequisites before invoking.'
            : 'Readiness could not be established. This is not a confirmation that live inference is available.'}
      </p>
      {setup.readiness ? (
        <>
          <p className="heimdall-diagram-caption">
            Configuration checked at {setup.readiness.checkedAt}. This is not a verified provider
            call.
          </p>
          <ul>
            {setup.readiness.components
              .filter((component) => component.state !== 'ready')
              .map((component) => (
                <li key={component.id}>
                  <strong>
                    {component.id}: {component.state.replaceAll('_', ' ')}
                  </strong>{' '}
                  — {component.reasons.join('; ') || 'No reason supplied.'}
                  {component.requiresOperatorAction
                    ? ' The deployment administrator must resolve this.'
                    : ''}
                </li>
              ))}
          </ul>
        </>
      ) : null}
      {setup.errors.length ? <p role="alert">{setup.errors.join(' · ')}</p> : null}
      <nav aria-label="Request prerequisites" className="heimdall-actions">
        <Link href={`/console/applications${query}`}>Applications</Link>
        <Link href={`/console/policies${query}`}>Published policies</Link>
        <Link href={`/console/keys${query}`}>Issue a key</Link>
        <Link href={`/console/connections${query}`}>Provider connections</Link>
        <Link href={`/console/models${query}`}>Model evidence</Link>
      </nav>
    </section>
  );
}
