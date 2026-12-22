'use client';

import { useActionState } from 'react';
import type { OperatorActionState } from '@/lib/operator-actions';

type Action = (prev: OperatorActionState | null, form: FormData) => Promise<OperatorActionState>;

/**
 * Operator form wrapper (FE072). Pending and error states are accessible, and a
 * refusal from the gateway (for example attempting to disable a protected
 * invariant) is shown verbatim — the UI never reports success the server denied.
 */
export function OperatorForm({
  action,
  fields,
  submitLabel,
  children,
}: {
  action: Action;
  fields: Record<string, string | number | null | undefined>;
  submitLabel: string;
  children?: React.ReactNode;
}) {
  const [state, formAction, pending] = useActionState(action, null);
  return (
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
    </form>
  );
}
