import { redirect } from 'next/navigation';
import { cookies } from 'next/headers';
import { getConsoleSession, revokeConsoleSession } from '@/lib/console-session';

/**
 * Sign out (FE035).
 *
 * **Revocation happens first.** Clearing the browser's cookie is not a sign-out: the
 * session token stays valid at the gateway until it expires, so anyone who captured it
 * keeps access — and this route previously did only the cookie while its own comment
 * claimed the gateway revocation happened. `revokeConsoleSession` performs it with the
 * session's CSRF token, and the cookie is then cleared regardless of the outcome: a local
 * cookie that outlives a revoked session is a lie in the other direction, and a stale
 * cookie is exactly what this route exists to prevent.
 *
 * The gateway result is not surfaced to the visitor. A sign-out that reports failure
 * invites a retry that cannot succeed, and there is nothing useful for them to do about a
 * revocation that did not reach the server — the cookie is gone either way, and the
 * session expires on its own.
 */
export async function POST() {
  const session = await getConsoleSession();
  if (session !== null) await revokeConsoleSession(session);

  const store = await cookies();
  for (const cookie of store.getAll()) {
    if (cookie.name === 'heimdall_session') {
      store.set(cookie.name, '', { path: '/', maxAge: 0, httpOnly: true, sameSite: 'lax' });
    }
  }
  redirect('/signin?signedOut=1');
}
