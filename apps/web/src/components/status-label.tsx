import type { ReactNode } from 'react';

export type StatusTone = 'neutral' | 'positive' | 'caution' | 'danger';

/**
 * A status label that never depends on colour alone (FE007/FE013): it always
 * carries text, and the tone only changes emphasis. Used for the
 * live/demo/estimated/unknown/uncertain vocabulary the product requires.
 */
export function StatusLabel({
  children,
  tone = 'neutral',
}: {
  children: ReactNode;
  tone?: StatusTone;
}) {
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
        color: `var(--status-${tone}-fg, inherit)`,
        background: `var(--status-${tone}-bg, transparent)`,
      }}
    >
      {children}
    </span>
  );
}
