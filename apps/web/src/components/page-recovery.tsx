'use client';
import { BrandMark } from './brand';

export function PageRecovery({
  error,
  retry,
}: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  return (
    <main className="heimdall-shell heimdall-system-state" id="main">
      <BrandMark />
      <h1>This page couldn’t load.</h1>
      <p>
        Try loading it again. If you were making a model call, check your request activity before
        submitting another invocation.
      </p>
      {error.digest ? (
        <p>
          Page reference: <code>{error.digest}</code>
        </p>
      ) : null}
      <div className="heimdall-actions">
        <button className="heimdall-button" type="button" onClick={retry}>
          Try loading again
        </button>
        <a href="/console/requests">Check request activity</a>
        <a href="/support">Get help</a>
      </div>
    </main>
  );
}
