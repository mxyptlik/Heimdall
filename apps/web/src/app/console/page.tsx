import { redirect } from 'next/navigation';
import Link from 'next/link';
import { ConsoleShell } from '@/components/console-shell';
import { getConsoleSession, consoleApi } from '@/lib/console-session';
import { ActionForm } from '@/components/action-form';
import { createWorkspaceAction } from '@/lib/console-actions';

export const metadata = { title: 'Console', alternates: { canonical: '/console' } };

interface OnboardingStep {
  readonly id: string;
  readonly title: string;
  readonly done: boolean;
  readonly action: string | null;
  readonly href: string | null;
  readonly operatorAction: boolean;
}

interface OnboardingProgress {
  readonly steps: readonly OnboardingStep[];
  readonly completed: number;
  readonly total: number;
  readonly nextStep: string | null;
  readonly liveVerified: boolean;
  readonly canResume: boolean;
}

/**
 * Console overview and first-success checklist (FE035/FE036). This is a real
 * authenticated surface: when no session resolves, the user is sent to sign-in
 * rather than shown a fake dashboard. The checklist is derived from server-side
 * state, so the verified-request step cannot be ticked by a synthetic
 * walkthrough, and the page states plainly when live inference is not configured.
 */
export default async function ConsolePage({
  searchParams,
}: {
  searchParams: Promise<{ workspace?: string }>;
}) {
  const session = await getConsoleSession();
  if (!session) redirect('/signin?returnTo=/console');
  const params = await searchParams;
  const workspaces = session.context.workspaces;
  const activeWorkspaceId = workspaces.some(
    (workspace) => workspace.workspaceId === params.workspace,
  )
    ? params.workspace!
    : (workspaces[0]?.workspaceId ?? null);

  let onboarding: OnboardingProgress | null = null;
  if (activeWorkspaceId) {
    const loaded = await consoleApi<OnboardingProgress>(
      `/console/v1/workspaces/${encodeURIComponent(activeWorkspaceId)}/onboarding`,
      { cookieHeader: session.cookieHeader },
    );
    if (loaded.ok) onboarding = loaded.value;
  }

  return (
    <ConsoleShell
      workspaces={workspaces}
      activeWorkspaceId={activeWorkspaceId}
      accountLabel={session.context.displayName ?? session.context.email}
    >
      <h1>Overview</h1>
      {workspaces.length === 0 ? (
        <section className="heimdall-card">
          <h2>Create your first workspace</h2>
          <p>
            A workspace holds your applications, policies and keys. Nothing is issued until you
            create one.
          </p>
          <ActionForm action={createWorkspaceAction} fields={{}} submitLabel="Create workspace">
            <div className="heimdall-field">
              <label htmlFor="workspace-name">Workspace name</label>
              <input
                id="workspace-name"
                name="name"
                required
                maxLength={160}
                autoComplete="organization"
              />
            </div>
          </ActionForm>
        </section>
      ) : (
        <>
          <p className="heimdall-lede">
            Signed in as {session.context.email}
            {session.context.emailVerified ? ' (verified)' : ' (verification pending)'}.
          </p>
          <section className="heimdall-card" aria-labelledby="next-steps">
            <h2 id="next-steps">
              Set-up checklist
              {onboarding ? ` — ${onboarding.completed} of ${onboarding.total} complete` : ''}
            </h2>
            {onboarding === null ? (
              <p role="status">
                The checklist could not be loaded. Reload the page; nothing is marked complete until
                the gateway reports it.
              </p>
            ) : (
              <>
                <ol>
                  {onboarding.steps.map((step) => (
                    <li key={step.id}>
                      <strong>
                        {step.done ? '✓ ' : ''}
                        {step.title}
                      </strong>
                      {step.done ? (
                        ' — done'
                      ) : step.action ? (
                        <>
                          {' — '}
                          {step.action} {step.href ? <Link href={step.href}>Open</Link> : null}
                          {step.operatorAction ? ' (requires an admin)' : ''}
                        </>
                      ) : null}
                    </li>
                  ))}
                </ol>
                <p role="status">
                  {onboarding.liveVerified
                    ? 'A real request has been recorded for this workspace.'
                    : 'No real request has been recorded yet. The final step completes only when the gateway sees one; a synthetic walkthrough does not count.'}
                </p>
              </>
            )}
            <p>
              Live inference requires a configured provider connection; the readiness page states
              exactly what is missing and never reports ready without it.
            </p>
          </section>
        </>
      )}
    </ConsoleShell>
  );
}
