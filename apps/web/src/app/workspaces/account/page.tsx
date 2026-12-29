import Link from 'next/link';
import { redirect } from 'next/navigation';
import { DeleteAccount } from '@/components/workspace/delete-dialogs';
import { PageHead, Shell } from '@/components/workspace/shell';
import { signOut } from '@/lib/workspace-actions';
import { api, type Me, type Usage } from '@/lib/workspace-api';
import { Problem } from '@/lib/workspace-page';
import { count, dollars, ROLE_TEXT } from '@/lib/workspace-words';

export const metadata = { title: 'Your account', robots: { index: false } };

/** One person: what they used in each workspace, and leaving Heimdall. */
export default async function AccountPage() {
  const me = await api<Me>('/auth/me');
  if (!me.ok) {
    if (me.status === 401) redirect('/workspaces?next=/workspaces/account');
    return <Problem what="Account" why={me} />;
  }
  const { id, email, workspaces } = me.value;
  const mine = await Promise.all(
    workspaces.map(async (workspace) => {
      const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
      const usage = await api<Usage>(`/v1${home}/usage?period=month&person=${id}`);
      return { workspace, home, usage };
    }),
  );
  return (
    <Shell email={email}>
      <PageHead title="Your account">{email}</PageHead>
      <section aria-labelledby="mine" className="grid gap-3">
        <h2 id="mine">What you used in the last 30 days</h2>
        {mine.length === 0 ? (
          <p>You are not in a workspace.</p>
        ) : (
          <ul className="hd-rows">
            {mine.map(({ workspace, home, usage }) => (
              <li key={workspace.id} className="hd-row">
                <span className="min-w-0 flex-1">
                  <Link className="font-semibold" href={`${home}/usage?person=${id}`}>
                    {workspace.name}
                  </Link>
                  <span className="hd-hint block">{ROLE_TEXT[workspace.role].name}</span>
                </span>
                <span>
                  {usage.ok
                    ? `${dollars(usage.value.total.cost)}, ${count(usage.value.total.requests)} requests`
                    : usage.message}
                </span>
              </li>
            ))}
          </ul>
        )}
        <p className="hd-hint">This counts requests made with the keys you created.</p>
      </section>
      <section aria-labelledby="devices" className="grid justify-items-start gap-3">
        <h2 id="devices">Signed in somewhere else?</h2>
        <form action={signOut} className="m-0">
          <button type="submit" name="everywhere" value="true" className="hd-btn">
            Sign out on every device
          </button>
        </form>
      </section>
      <section aria-labelledby="delete" className="grid justify-items-start gap-3">
        <h2 id="delete">Delete your account</h2>
        <p>
          If you are the only owner of a workspace, delete that workspace or name another owner
          first.
        </p>
        <DeleteAccount email={email} />
      </section>
    </Shell>
  );
}
