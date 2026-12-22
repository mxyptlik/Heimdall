import { AuthShell } from '@/components/auth-shell';
import { loadAuthOptions } from '@/lib/auth-options';
import { safeReturnTo } from '@/lib/return-to';
import { AuthForm } from '@/components/auth-forms';

export const metadata = { title: 'Sign in', alternates: { canonical: '/signin' } };

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; returnTo?: string; signedOut?: string }>;
}) {
  const { error, returnTo, signedOut } = await searchParams;
  const options = await loadAuthOptions();
  return (
    <AuthShell>
      {signedOut ? (
        <p role="status" className="mb-4 text-muted">
          You are signed out. The session was revoked on the server, not just cleared in this
          browser.
        </p>
      ) : null}
      <AuthForm mode="signin" options={options} returnTo={safeReturnTo(returnTo)} />
      {error === 'google_unavailable' ? (
        <p role="alert">Google sign-in is not configured yet.</p>
      ) : null}
    </AuthShell>
  );
}
