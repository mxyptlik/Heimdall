import type { ButtonHTMLAttributes, ReactNode } from 'react';

/**
 * Accessible primitives (FE013). Styling uses the semantic tokens from FE007.
 * Every interactive control has a visible label, a focus style, and no
 * click-only hidden action.
 */

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  readonly variant?: 'primary' | 'secondary' | 'danger';
  readonly loading?: boolean;
  readonly children: ReactNode;
}

const BUTTON_BASE: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  minHeight: 44,
  gap: 'var(--space-2, 8px)',
  padding: '8px 16px',
  borderRadius: 'var(--radius-md, 10px)',
  border: '1px solid var(--border)',
  font: 'inherit',
  fontWeight: 600,
  cursor: 'pointer',
};

function buttonColors(variant: ButtonProps['variant']): React.CSSProperties {
  if (variant === 'primary') {
    return {
      background: 'var(--accent)',
      color: 'var(--text-on-accent)',
      borderColor: 'var(--accent)',
    };
  }
  if (variant === 'danger') {
    return {
      background: 'var(--status-danger-bg)',
      color: 'var(--status-danger-fg)',
      borderColor: 'currentColor',
    };
  }
  return { background: 'transparent', color: 'var(--accent)', borderColor: 'var(--accent)' };
}

export function Button({
  variant = 'primary',
  loading = false,
  disabled,
  children,
  ...rest
}: ButtonProps) {
  const isDisabled = Boolean(disabled) || loading;
  return (
    <button
      {...rest}
      className={`heimdall-ui-button ${rest.className ?? ''}`.trim()}
      type={rest.type ?? 'button'}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      style={{
        ...BUTTON_BASE,
        ...buttonColors(variant),
        opacity: isDisabled ? 0.6 : 1,
        ...rest.style,
      }}
    >
      {loading ? <Spinner label="Working" /> : null}
      {children}
    </button>
  );
}

/**
 * A link styled as a button. It is an anchor, so it cannot carry an onClick that
 * silently performs a state change without a destination.
 */
export function LinkButton({
  href,
  variant = 'secondary',
  children,
  ...rest
}: { href: string; variant?: ButtonProps['variant']; children: ReactNode } & Omit<
  React.AnchorHTMLAttributes<HTMLAnchorElement>,
  'href'
>) {
  return (
    <a
      {...rest}
      className={`heimdall-ui-button ${rest.className ?? ''}`.trim()}
      href={href}
      style={{ ...BUTTON_BASE, ...buttonColors(variant), ...rest.style }}
    >
      {children}
    </a>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <span
      role="status"
      aria-live="polite"
      style={{
        width: 14,
        height: 14,
        border: '2px solid currentColor',
        borderTopColor: 'transparent',
        borderRadius: '50%',
        display: 'inline-block',
      }}
    >
      <span className="heimdall-sr-only">{label}</span>
    </span>
  );
}

export type StatusTone =
  | 'live'
  | 'demo'
  | 'estimated'
  | 'uncertain'
  | 'unknown'
  | 'stale'
  | 'neutral'
  | 'positive'
  | 'caution'
  | 'danger';

const TONE_ROLE: Record<StatusTone, string> = {
  live: 'positive',
  demo: 'caution',
  estimated: 'caution',
  uncertain: 'caution',
  unknown: 'neutral',
  stale: 'caution',
  neutral: 'neutral',
  positive: 'positive',
  caution: 'caution',
  danger: 'danger',
};

/**
 * A status label that never relies on colour alone: it always renders text and
 * sets an explicit tone role. `live`/`demo`/`estimated`/`uncertain`/`unknown`
 * are first-class states.
 */
export function StatusBadge({
  tone = 'neutral',
  children,
}: {
  tone?: StatusTone;
  children: ReactNode;
}) {
  const role = TONE_ROLE[tone];
  return (
    <span
      data-tone={tone}
      style={{
        display: 'inline-block',
        padding: '2px 8px',
        borderRadius: 'var(--radius-pill, 999px)',
        border: '1px solid currentColor',
        fontSize: 'var(--font-size-xs, 0.75rem)',
        fontWeight: 600,
        color: `var(--status-${role}-fg)`,
        background: `var(--status-${role}-bg)`,
      }}
    >
      {children}
    </span>
  );
}

export function Skeleton({ label = 'Loading' }: { label?: string }) {
  return (
    <span
      role="status"
      aria-live="polite"
      style={{
        display: 'block',
        height: '1em',
        borderRadius: 'var(--radius-sm, 6px)',
        background: 'var(--surface-sunken)',
      }}
    >
      <span className="heimdall-sr-only">{label}</span>
    </span>
  );
}

/** An inline unknown/absent value. Never rendered as 0 or a plausible number. */
export function UnknownValue({ label = 'unknown' }: { label?: string }) {
  return (
    <span style={{ color: 'var(--text-secondary)' }} aria-label={`not available: ${label}`}>
      — <span className="heimdall-sr-only">{label}</span>
    </span>
  );
}
