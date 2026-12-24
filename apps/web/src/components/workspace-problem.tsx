import Link from 'next/link';
import { WorkspaceShell } from './workspace-shell';

/** What a `/workspaces` page shows when its data could not be read. */
export function WorkspaceProblem({
  what,
  problem,
  email,
}: {
  what: string;
  problem: { readonly status: number; readonly message: string };
  email?: string | undefined;
}) {
  return (
    <WorkspaceShell {...(email ? { email } : {})}>
      <h1>{problem.status === 404 ? `${what} not found` : 'Something went wrong'}</h1>
      <p role="alert">{problem.message}</p>
      <Link href="/workspaces">All workspaces</Link>
    </WorkspaceShell>
  );
}
