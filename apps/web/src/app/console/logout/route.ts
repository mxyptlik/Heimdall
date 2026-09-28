import { redirect } from 'next/navigation';
import { cookies } from 'next/headers';

/**
 * Sign-out (FE035). Clears the browser's session cookie and redirects; the
 * gateway also revokes the session when its logout endpoint is reached with a
 * CSRF token. This route only clears the cookie as a fallback so that a stale
 * cookie can never keep a user "signed in" in the browser.
 */
export async function POST() {
  const store = await cookies();
  for (const cookie of store.getAll()) {
    if (cookie.name === 'heimdall_session') {
      store.set(cookie.name, '', { path: '/', maxAge: 0, httpOnly: true, sameSite: 'lax' });
    }
  }
  redirect('/signin?error=expired');
}
