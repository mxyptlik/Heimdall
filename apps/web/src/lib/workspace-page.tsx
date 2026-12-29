import Link from 'next/link';
import { redirect } from 'next/navigation';
import type { ReactElement } from 'react';
import { Shell } from '@/components/workspace/shell';
import { api, type Me, type Result, type Workspace } from './workspace-api';

export type Loaded =
  | { readonly me: Me; readonly workspace: Workspace; readonly problem?: undefined }
  | { readonly problem: ReactElement };

/** What is shown when a page's data could not be read. */
export function Problem({
  what,
  why,
  email,
}: {
  what: string;
  why: { readonly status: number; readonly message: string };
  email?: string | undefined;
}) {
  return (
    <Shell email={email}>
      <h1>{why.status === 404 ? `${what} not found` : 'Something went wrong'}</h1>
      <p role="alert">{why.message}</p>
      <p>
        <Link href="/workspaces">Go to your workspaces</Link>
      </p>
    </Shell>
  );
}

/** Who is signed in and which workspace this is. Asks to sign in first if needed. */
export async function load(workspaceId: string, path: string): Promise<Loaded> {
  const home = `/workspaces/${encodeURIComponent(workspaceId)}`;
  const [me, found]: [Result<Me>, Result<Workspace>] = await Promise.all([
    api<Me>('/auth/me'),
    api<Workspace>(`/v1${home}`),
  ]);
  if (!me.ok) {
    if (me.status === 401) redirect(`/workspaces?next=${encodeURIComponent(`${home}${path}`)}`);
    return { problem: <Problem what="Workspace" why={me} /> };
  }
  if (!found.ok) {
    return { problem: <Problem what="Workspace" why={found} email={me.value.email} /> };
  }
  return { me: me.value, workspace: found.value };
}
