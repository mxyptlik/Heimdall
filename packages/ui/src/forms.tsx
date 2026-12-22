import { useId } from 'react';
import type {
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from 'react';

/**
 * Form primitives (FE013; Tailwind migration W05). Every control is associated
 * with a visible label, errors are announced via `aria-describedby` and
 * `role="alert"`, and required fields expose `aria-required`.
 *
 * The public API is unchanged from the pre-migration version; only the styling
 * mechanism changed, from inline style objects to token-backed utilities.
 */

export interface FieldProps {
  readonly label: string;
  readonly hint?: string;
  readonly error?: string;
  readonly required?: boolean;
  readonly children: (ids: {
    inputId: string;
    describedBy: string | undefined;
    required: boolean;
  }) => ReactNode;
}

export function Field({ label, hint, error, required, children }: FieldProps) {
  const id = useId();
  const inputId = `${id}-input`;
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined;
  return (
    <div className="grid gap-1">
      <label htmlFor={inputId} className="font-semibold">
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </label>
      {hint ? (
        <span id={hintId} className="text-sm text-muted">
          {hint}
        </span>
      ) : null}
      {children({ inputId, describedBy, required: required === true })}
      {error ? (
        <span id={errorId} role="alert" className="text-status-danger-fg">
          {error}
        </span>
      ) : null}
    </div>
  );
}

/**
 * Shared control styling. `min-h-11` is the 44px touch target the pre-migration
 * version enforced inline, so the accessible size is preserved rather than
 * inherited from a browser default.
 */
const CONTROL =
  'w-full min-h-11 rounded-sm border border-muted bg-surface px-2.5 py-2 ' +
  'text-ink font-[inherit] focus-visible:outline-3 focus-visible:outline-focus-ring ' +
  'focus-visible:outline-offset-2';

export function Input({
  inputId,
  describedBy,
  required,
  ...rest
}: { inputId: string; describedBy: string | undefined } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...rest}
      id={inputId}
      aria-describedby={describedBy}
      aria-required={required || undefined}
      required={required}
      aria-invalid={rest['aria-invalid']}
      className={`${CONTROL} ${rest.className ?? ''}`.trim()}
    />
  );
}

export function Textarea({
  inputId,
  describedBy,
  required,
  ...rest
}: {
  inputId: string;
  describedBy: string | undefined;
} & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      {...rest}
      id={inputId}
      aria-describedby={describedBy}
      aria-required={required || undefined}
      required={required}
      className={`${CONTROL} min-h-24 ${rest.className ?? ''}`.trim()}
    />
  );
}

export function Select({
  inputId,
  describedBy,
  required,
  children,
  ...rest
}: { inputId: string; describedBy: string | undefined } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      {...rest}
      id={inputId}
      aria-describedby={describedBy}
      aria-required={required || undefined}
      required={required}
      className={`${CONTROL} ${rest.className ?? ''}`.trim()}
    >
      {children}
    </select>
  );
}

/** A labelled switch with an accessible name and pressed state. */
export function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <label className="inline-flex items-center gap-2">
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.currentTarget.checked)}
        className="size-4 accent-accent"
      />
      <span>{label}</span>
    </label>
  );
}
