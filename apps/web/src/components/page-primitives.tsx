import Link from 'next/link';
import type { ReactNode } from 'react';

/**
 * Public-surface layout primitives (W14).
 *
 * These replace the shared `heimdall-hero`, `heimdall-section`, `heimdall-card`,
 * `heimdall-notice`, `heimdall-actions`, `heimdall-lede` and `heimdall-button`
 * classes. Two reasons for components rather than repeating utility strings on every
 * page:
 *
 * 1. the utility set that reproduces the approved composition is long, and repeating
 *    it across 39 pages is how a design drifts;
 * 2. the typography below previously lived in global `h1`/`h2` rules, so a migrated
 *    page must carry it explicitly or it would fall back to a browser default the
 *    moment those rules are removed in W16.
 *
 * The values are the approved public-surface measurements, not new choices. The
 * `warm` accent underline is intentionally absent: nothing here adds a new visual
 * idea.
 */

/** The display heading treatment the global `h1` rule used to supply. */
const H1 =
  'font-display font-normal leading-[1.2] tracking-[-0.035em] text-ink [text-wrap:balance]';

export function PageHero({ children }: { children: ReactNode }) {
  return (
    <section className="pt-[90px] pb-16 max-[640px]:pt-14 max-[640px]:pb-10">{children}</section>
  );
}

export function PageTitle({ children }: { children: ReactNode }) {
  return <h1 className={`${H1} mb-5 max-w-[17ch] text-[clamp(3rem,6vw,6rem)]`}>{children}</h1>;
}

export function PageSection({
  children,
  id,
  labelledBy,
}: {
  children: ReactNode;
  id?: string;
  labelledBy?: string;
}) {
  return (
    <section id={id} aria-labelledby={labelledBy} className="border-t border-border py-16">
      {children}
    </section>
  );
}

export function SectionTitle({ children, id }: { children: ReactNode; id?: string }) {
  return (
    <h2 id={id} className="mb-4 text-2xl leading-[1.2] tracking-[-0.015em] text-ink">
      {children}
    </h2>
  );
}

export function Lede({ children }: { children: ReactNode }) {
  return <p className="max-w-[68ch] text-lg leading-[1.75] text-muted">{children}</p>;
}

export function Card({ children, labelledBy }: { children: ReactNode; labelledBy?: string }) {
  return (
    <section aria-labelledby={labelledBy} className="min-w-0 border-t border-border py-7">
      {children}
    </section>
  );
}

export function Notice({
  children,
  role = 'status',
}: {
  children: ReactNode;
  role?: 'status' | 'note' | 'alert';
}) {
  return (
    <div
      role={role}
      className="max-w-[78ch] rounded-md border border-border bg-surface-sunken px-5 py-4 text-sm leading-[1.7] text-muted"
    >
      {children}
    </div>
  );
}

export function Actions({ children }: { children: ReactNode }) {
  return <div className="mt-7 flex flex-wrap items-center gap-3">{children}</div>;
}

/** The primary action. An anchor, styled as a button. */
export function ButtonLink({
  href,
  children,
  variant = 'primary',
}: {
  href: string;
  children: ReactNode;
  variant?: 'primary' | 'secondary';
}) {
  const base =
    'inline-flex min-h-[46px] items-center justify-center gap-2 rounded-md border px-5 py-3 font-semibold no-underline';
  const styles =
    variant === 'primary'
      ? 'border-accent bg-accent text-on-accent hover:brightness-110'
      : 'border-accent bg-transparent text-accent hover:bg-surface-sunken';
  return (
    <Link className={`${base} ${styles}`} href={href}>
      {children}
    </Link>
  );
}
