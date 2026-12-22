import { NextResponse } from 'next/server';
import { getConsoleSession } from '@/lib/console-session';

/**
 * Diagnostic bundle download (FE052). A thin presentation adapter: it forwards
 * the caller's own session to the gateway and streams the redacted bundle back.
 * No business rule lives here, nothing is persisted, and nothing is transmitted
 * anywhere except to the browser that asked for it.
 */
export async function GET(request: Request): Promise<Response> {
  const session = await getConsoleSession();
  if (!session) {
    return NextResponse.json({ error: { code: 'UNAUTHENTICATED' } }, { status: 401 });
  }
  const workspace = new URL(request.url).searchParams.get('workspace');
  const apiBase = process.env['HEIMDALL_CONSOLE_API_URL'] ?? 'http://127.0.0.1:8080';
  const suffix = workspace ? `?workspace=${encodeURIComponent(workspace)}` : '';
  try {
    const response = await fetch(`${apiBase}/console/v1/diagnostics/bundle${suffix}`, {
      headers: { cookie: session.cookieHeader, accept: 'application/json' },
      cache: 'no-store',
    });
    const body = await response.text();
    return new NextResponse(body, {
      status: response.status,
      headers: {
        'content-type': 'application/json',
        'content-disposition': 'attachment; filename="heimdall-diagnostics.json"',
      },
    });
  } catch {
    return NextResponse.json({ error: { code: 'UNREACHABLE' } }, { status: 502 });
  }
}
