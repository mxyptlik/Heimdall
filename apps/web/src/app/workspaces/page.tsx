import Link from 'next/link';
import { redirect } from 'next/navigation';
import { Shell } from '@/components/workspace/shell';
import { api, signInOptions, type Me } from '@/lib/workspace-api';
import { ROLE_TEXT } from '@/lib/workspace-words';

export const metadata = { title: 'Your workspaces', robots: { index: false } };

const PROBLEMS: Record<string, string> = {
  NOT_INVITED:
    'That Google account has no invitation. Ask someone in the workspace to invite the exact address you sign in with. It must be a Gmail or Google Workspace address.',
  EMAIL_NOT_VERIFIED: 'Google has not verified that address yet. Verify it, then try again.',
  SIGN_IN_UNAVAILABLE: 'Google sign-in is not answering. Try again soon.',
  SIGN_OUT_FAILED: 'You are still signed in, because Heimdall did not answer. Try again.',
  SIGNED_UP_RECENTLY:
    'You already had a workspace here in the last 30 days. Try again later, or ask someone to invite you.',
  TOO_MANY_SIGN_UPS: 'Many people signed up today. Try again tomorrow.',
};

/** Only a page of a workspace. The server also refuses to send anyone to another site. */
const NEXT = /^\/workspaces\/[A-Za-z0-9_%.~/-]{1,300}$/;

type Search = Record<string, string | string[] | undefined>;

export default async function WorkspacesPage({ searchParams }: { searchParams: Promise<Search> }) {
  const { problem, next, all } = await searchParams;
  const me = await api<Me>('/auth/me');
  const goTo = typeof next === 'string' && NEXT.test(next) ? next : '/workspaces';
  const notice =
    typeof problem === 'string' ? (
      <p role="alert" className="hd-error">
        {PROBLEMS[problem] ?? 'Sign-in was not completed. Try again.'}
      </p>
    ) : null;

  if (!me.ok && me.status !== 401) {
    return (
      <Shell>
        <h1>Your workspaces</h1>
        <p role="alert">{me.message}</p>
      </Shell>
    );
  }
  if (!me.ok) {
    const options = await signInOptions();
    return (
      <Shell>
        <div className="mx-auto grid w-full max-w-md gap-6 py-8">
          <h1>{options?.sign_up ? 'Sign in or create an account' : 'Sign in'}</h1>
          {notice}
          {goTo !== '/workspaces' ? (
            <p>You were signed out. Sign in to go back to where you were.</p>
          ) : null}
          {options === null ? (
            <p role="alert">Heimdall is not answering. Try again soon.</p>
          ) : options.google ? (
            <>
              {/* A plain link: the API answers this address, not a page. */}
              <a
                className="hd-btn hd-btn--main min-h-12 text-base"
                href={`/auth/sign-in?return_to=${encodeURIComponent(goTo)}`}
              >
                Continue with Google
              </a>
              <p className="hd-hint">
                Google tells Heimdall only your email address and an account number. There is no
                Heimdall password.
              </p>
              <p className="hd-hint">
                {options.sign_up
                  ? 'New here? You get a workspace of your own the first time you sign in.'
                  : 'New here? You need an invitation. Ask someone in the workspace to invite you, or '}
                {options.sign_up ? null : <Link href="/self-host">run your own server</Link>}
                {options.sign_up ? null : '.'}
              </p>
            </>
          ) : (
            <p role="alert">
              Sign-in is not set up on this server yet. The person who runs it can{' '}
              <Link href="/self-host#sign-in">turn it on</Link>.
            </p>
          )}
        </div>
      </Shell>
    );
  }

  const { workspaces, email } = me.value;
  const only = workspaces.length === 1 ? workspaces[0] : undefined;
  if (only && !notice && !all) redirect(`/workspaces/${encodeURIComponent(only.id)}`);
  return (
    <Shell email={email}>
      <h1>Your workspaces</h1>
      {notice}
      {workspaces.length === 0 ? (
        <div className="hd-panel grid gap-2">
          <h2>You are not in a workspace yet</h2>
          <p>Ask someone to invite {email}, then sign in again.</p>
        </div>
      ) : (
        <ul className="hd-rows">
          {workspaces.map((workspace) => (
            <li key={workspace.id} className="hd-row">
              <Link
                className="font-semibold"
                href={`/workspaces/${encodeURIComponent(workspace.id)}`}
              >
                {workspace.name}
              </Link>
              <span className="hd-hint">
                {workspace.status === 'suspended' ? 'Suspended · ' : ''}
                {ROLE_TEXT[workspace.role].name}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Shell>
  );
}
