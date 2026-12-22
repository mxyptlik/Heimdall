import type { ButtonHTMLAttributes, ReactNode } from 'react';

/**
 * Accessible primitives (FE013; Tailwind migration W05). Styling is expressed as
 * Tailwind utilities that resolve through the semantic tokens
 * (`apps/web/src/styles/tailwind-theme.css`), so a single class adapts across
 * light, explicit dark and system dark without `dark:` duplication.
 *
 * The public props, ARIA attributes and behaviour are unchanged from the
 * pre-migration version: every interactive control keeps a visible label, a focus
 * style, a 44px minimum touch target and no click-only hidden action. Variants are
 * lookup tables rather than conditional class strings so they stay readable and
 * cannot silently drift.
 */

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  readonly variant?: 'primary' | 'secondary' | 'danger';
  readonly loading?: boolean;
  readonly children: ReactNode;
}

/** Shared across Button and LinkButton so the two cannot diverge. */
const BUTTON_BASE =
  'inline-flex items-center justify-center gap-2 min-h-11 px-4 py-2 rounded-md border ' +
  'font-semibold cursor-pointer no-underline transition-colors duration-150 ease-out';

const BUTTON_VARIANTS: Record<NonNullable<ButtonProps['variant']>, string> = {
  primary: 'bg-accent text-on-accent border-accent',
  secondary: 'bg-transparent text-accent border-accent',
  danger: 'bg-status-danger-bg text-status-danger-fg border-current',
};

function buttonClass(variant: ButtonProps['variant']): string {
  return `${BUTTON_BASE} ${BUTTON_VARIANTS[variant ?? 'primary']}`;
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
      className={`${buttonClass(variant)} disabled:opacity-60 disabled:cursor-not-allowed ${rest.className ?? ''}`.trim()}
      type={rest.type ?? 'button'}
      disabled={isDisabled}
      aria-busy={loading || undefined}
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
    <a {...rest} className={`${buttonClass(variant)} ${rest.className ?? ''}`.trim()} href={href}>
      {children}
    </a>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <span
      role="status"
      aria-live="polite"
      className="inline-block size-3.5 rounded-full border-2 border-current border-t-transparent motion-safe:animate-spin"
    >
      <span className="sr-only">{label}</span>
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
 * Tone → utility map. Written out rather than interpolated because Tailwind
 * extracts class names statically; a template such as
 * `bg-status-${role}-bg` would not be generated at all.
 */
const TONE_CLASSES: Record<string, string> = {
  neutral: 'bg-status-neutral-bg text-status-neutral-fg',
  positive: 'bg-status-positive-bg text-status-positive-fg',
  caution: 'bg-status-caution-bg text-status-caution-fg',
  danger: 'bg-status-danger-bg text-status-danger-fg',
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
      className={`inline-block rounded-pill border border-current px-2 py-0.5 text-xs font-semibold ${TONE_CLASSES[role]}`}
    >
      {children}
    </span>
  );
}

export function Skeleton({ label = 'Loading' }: { label?: string }) {
  return (
    <span role="status" aria-live="polite" className="block h-[1em] rounded-sm bg-surface-sunken">
      <span className="sr-only">{label}</span>
    </span>
  );
}

/** An inline unknown/absent value. Never rendered as 0 or a plausible number. */
export function UnknownValue({ label = 'unknown' }: { label?: string }) {
  return (
    <span className="text-muted" aria-label={`not available: ${label}`}>
      — <span className="sr-only">{label}</span>
    </span>
  );
}
