import { AuthShell } from '@/components/auth-shell';
import { loadAuthOptions } from '@/lib/auth-options';
import { safeReturnTo } from '@/lib/return-to';
import { AuthForm } from '@/components/auth-forms';

export const metadata = { title: 'Create your account', alternates: { canonical: '/signup' } };

export default async function SignUpPage({
  searchParams,
}: {
  searchParams: Promise<{ returnTo?: string }>;
}) {
  const { returnTo } = await searchParams;
  const options = await loadAuthOptions();
  return (
    <AuthShell>
      <AuthForm mode="signup" options={options} returnTo={safeReturnTo(returnTo)} />
    </AuthShell>
  );
}
