import Link from 'next/link';
import { WorkspaceShell } from '@/components/workspace-shell';
import { api, type Me } from '@/lib/workspace-api';

export const metadata = { title: 'Workspaces', robots: { index: false } };

const PROBLEMS: Record<string, string> = {
  NOT_INVITED:
    'That Google account has no invitation. Ask a workspace owner to invite the exact address you sign in with. It must be a Gmail or Google Workspace address.',
  EMAIL_NOT_VERIFIED: 'Google has not verified that address yet. Verify it, then try again.',
  SIGN_IN_UNAVAILABLE: 'Google sign-in is not answering. Try again soon.',
  SIGN_OUT_FAILED: 'You are still signed in, because Heimdall did not answer. Try again.',
};

export default async function WorkspacesPage({
  searchParams,
}: {
  searchParams: Promise<{ problem?: string | string[] }>;
}) {
  const { problem } = await searchParams;
  const me = await api<Me>('/auth/me');
  const notice =
    typeof problem === 'string' ? (
      <p role="alert" className="heimdall-notice">
        {PROBLEMS[problem] ?? 'Sign-in was not completed. Try again.'}
      </p>
    ) : null;

  if (!me.ok) {
    return (
      <WorkspaceShell>
        <h1>Workspaces</h1>
        {notice}
        {me.status === 401 ? (
          <>
            <p>Sign in with the Google account that was invited.</p>
            {/* A plain link: the API answers this address, not a page. */}
            <a className="heimdall-button" href="/auth/sign-in?return_to=/workspaces">
              Sign in with Google
            </a>
            <p className="mt-6">
              No invitation? Ask the person who runs this server, or{' '}
              <Link href="/self-host">run your own</Link>.
            </p>
          </>
        ) : (
          <p role="alert">{me.message}</p>
        )}
      </WorkspaceShell>
    );
  }
  return (
    <WorkspaceShell email={me.value.email}>
      <h1>Workspaces</h1>
      {notice}
      {me.value.workspaces.length === 0 ? (
        <p>You are not in any workspace. Ask an owner to invite you, then sign in again.</p>
      ) : (
        <ul className="m-0 grid list-none gap-4 p-0">
          {me.value.workspaces.map((workspace) => (
            <li key={workspace.id} className="heimdall-card">
              <h2>
                <Link href={`/workspaces/${encodeURIComponent(workspace.id)}`}>
                  {workspace.name}
                </Link>
              </h2>
              <p>
                Your role: {workspace.role}
                {workspace.status === 'suspended' ? '. This workspace is suspended.' : ''}
              </p>
            </li>
          ))}
        </ul>
      )}
    </WorkspaceShell>
  );
}
