// Server-only discovery of enabled authentication methods. No OAuth secret reaches the client.
export interface AuthOptions {
  password: boolean;
  google: boolean;
  emailDelivery: 'console' | 'disabled';
  unavailable: boolean;
}
export async function loadAuthOptions(): Promise<AuthOptions> {
  try {
    const base = process.env['HEIMDALL_CONSOLE_API_URL'] ?? 'http://127.0.0.1:8080';
    const response = await fetch(`${base}/console/v1/auth/methods`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(3000),
    });
    if (!response.ok) throw new Error('Authentication availability could not be loaded.');
    const data = (await response.json()) as Record<string, unknown>;
    if (typeof data.password !== 'boolean' || typeof data.google !== 'boolean')
      throw new Error('Invalid authentication response.');
    return {
      password: data.password,
      google: data.google,
      emailDelivery: data.emailDelivery === 'console' ? 'console' : 'disabled',
      unavailable: false,
    };
  } catch {
    return { password: false, google: false, emailDelivery: 'disabled', unavailable: true };
  }
}
