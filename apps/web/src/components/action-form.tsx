'use client';

import { useActionState } from 'react';
import type { ActionState } from '@/lib/console-actions';
import { CopyButton } from './copy-button';

type Action = (prev: ActionState | null, form: FormData) => Promise<ActionState>;

/**
 * A client form wrapper for a server action (FE037/FE038/FE040/FE042/FE046/FE049).
 * It shows pending and error states accessibly and never invents success: the
 * message comes from the action's real result. One-time secrets are rendered in a
 * labelled, non-persisted block with a warning.
 */
export function ActionForm({
  action,
  fields,
  submitLabel,
  children,
  secretLabel,
  confirmation,
}: {
  action: Action;
  fields: Record<string, string | number | null | undefined>;
  submitLabel: string;
  children?: React.ReactNode;
  secretLabel?: string;
  confirmation?: string;
}) {
  const [state, formAction, pending] = useActionState(action, null);
  const form = (
    <form action={formAction} className="heimdall-inline-form">
      {Object.entries(fields).map(([name, value]) =>
        value === undefined || value === null ? null : (
          <input key={name} type="hidden" name={name} value={String(value)} />
        ),
      )}
      {children}
      <button type="submit" disabled={pending} aria-busy={pending || undefined}>
        {pending ? 'Working…' : submitLabel}
      </button>
      {state ? (
        <p role={state.ok ? 'status' : 'alert'} className={state.ok ? '' : 'heimdall-form-error'}>
          {state.message}
        </p>
      ) : null}
      {state?.secret ? (
        <div className="heimdall-one-time-secret">
          <p role="alert">
            <strong>{secretLabel ?? 'One-time secret:'}</strong> copy it now. It cannot be shown
            again. Heimdall stores a verifier rather than this raw API-key secret.
          </p>
          <output aria-label={secretLabel ?? 'One-time secret'}>{state.secret}</output>
          <CopyButton text={state.secret} label="Copy secret" />
        </div>
      ) : null}
    </form>
  );
  return confirmation ? (
    <details className="heimdall-destructive-action">
      <summary>{submitLabel}…</summary>
      <p>{confirmation}</p>
      {form}
    </details>
  ) : (
    form
  );
}
