import { useId } from 'react';
import type {
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from 'react';

/**
 * Form primitives (FE013). Every control is associated with a visible label,
 * errors are announced via `aria-describedby` and `role="alert"`, and required
 * fields expose `aria-required`.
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
    <div style={{ display: 'grid', gap: 'var(--space-1, 4px)' }}>
      <label htmlFor={inputId} style={{ fontWeight: 600 }}>
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </label>
      {hint ? (
        <span
          id={hintId}
          style={{ color: 'var(--text-secondary)', fontSize: 'var(--font-size-sm, 0.875rem)' }}
        >
          {hint}
        </span>
      ) : null}
      {children({ inputId, describedBy, required: required === true })}
      {error ? (
        <span id={errorId} role="alert" style={{ color: 'var(--status-danger-fg)' }}>
          {error}
        </span>
      ) : null}
    </div>
  );
}

const CONTROL: React.CSSProperties = {
  width: '100%',
  minHeight: 44,
  padding: '8px 10px',
  borderRadius: 'var(--radius-sm, 6px)',
  border: '1px solid var(--muted)',
  background: 'var(--surface)',
  color: 'var(--text-primary)',
  font: 'inherit',
};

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
      style={{ ...CONTROL, ...rest.style }}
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
      style={{ ...CONTROL, minHeight: 96, ...rest.style }}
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
      style={{ ...CONTROL, ...rest.style }}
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
    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-2, 8px)' }}>
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.currentTarget.checked)}
      />
      <span>{label}</span>
    </label>
  );
}
