'use client';

import Link from 'next/link';

export function ConsoleRecovery({ workspaceId }: { workspaceId: string | null }) {
  const query = workspaceId ? `?workspace=${encodeURIComponent(workspaceId)}` : '';
  return (
    <div className="heimdall-actions" aria-label="Recovery options">
      <button type="button" onClick={() => window.location.reload()}>
        Retry this page
      </button>
      <Link href={`/console${query}`}>Workspace overview</Link>
      <Link href={`/console/support${query}`}>Get support</Link>
    </div>
  );
}
