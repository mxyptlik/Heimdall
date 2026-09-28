import { AuthShell } from '@/components/auth-shell';
import { loadAuthOptions } from '@/lib/auth-options';
import { safeReturnTo } from '@/lib/return-to';
import { AuthForm } from '@/components/auth-forms';

export const metadata = { title: 'Sign in', alternates: { canonical: '/signin' } };

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; returnTo?: string }>;
}) {
  const { error, returnTo } = await searchParams;
  const options = await loadAuthOptions();
  return (
    <AuthShell>
      <AuthForm mode="signin" options={options} returnTo={safeReturnTo(returnTo)} />
      {error === 'google_unavailable' ? (
        <p role="alert">Google sign-in is not configured yet.</p>
      ) : null}
    </AuthShell>
  );
}
