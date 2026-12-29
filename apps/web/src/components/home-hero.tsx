import Link from 'next/link';
import type { ReactNode } from 'react';
import { ScrollSculpture } from './scroll-sculpture';

/*
 * The founder-approved panoramic composition, on Tailwind utilities.
 *
 * Two rules make this translation faithful rather than approximate:
 *
 * 1. Where a property takes a different value above and below the 900px break —
 *    and the retired stylesheet did that for most properties — the two values are
 *    written as **disjoint** variants (`min-[901px]:` / `max-[901px]:`) instead of a
 *    base utility plus an override. Two *different* utility names that set the same
 *    property have no guaranteed order in the generated sheet, so "base plus `max-`
 *    override" would be a silent coin-flip. Disjoint variants cannot collide.
 *
 *    The pairing looks like an off-by-one and is the opposite of one: Tailwind
 *    compiles `max-[901px]:` to `@media not all and (min-width: 901px)`, which is
 *    "width < 901" — that is, "width <= 900", exactly the retired stylesheet's
 *    `@media (max-width: 900px)`. Writing `max-[900px]:` beside `min-[901px]:` would
 *    leave exactly 900px with *neither* branch, and an element whose `display`,
 *    `position` and grid template are all decided here would fall back to initial
 *    values at that single width — a broken hybrid, not a shifted breakpoint.
 *
 * 2. Coordinates come from the named `--r-*` plate variables in `tailwind-theme.css`
 *    rather than from inlined percentages, so the mapping from the 1505 x 1045
 *    artwork stays readable. Values that are dead — declared but unconditionally
 *    overridden by a later rule in the old file — are dropped rather than carried.
 *
 * `border-radius: 5px` is written as an arbitrary value on purpose: it is not a
 * token here (`--radius-sm` is 6px), and rounding it to a token would have changed
 * the button silhouette.
 */

/** Shared by every plate-positioned element. `max-width: none` is the initial value. */
const item = 'm-0 z-[1] min-[901px]:absolute max-[901px]:static';

/** Headline, intro and the two section texts widen to their parent on small screens. */
const itemFilled = `${item} max-[901px]:max-w-full max-[901px]:min-w-0`;

/** Masthead items keep their desktop coordinates but become a wrapping row of targets. */
const mastItem =
  'z-[1] text-inherit no-underline leading-[1.2] min-[901px]:absolute max-[901px]:static max-[901px]:inline-flex max-[901px]:h-auto max-[901px]:min-h-11 max-[901px]:w-auto max-[901px]:items-center';

const navLink = `${mastItem} min-[901px]:top-[1.66cqw] min-[901px]:text-[1.12cqw] max-[901px]:text-[0.8125rem]`;

/** Both actions share the geometry and motion of the retired `.primary`/`.secondary`. */
const button =
  'inline-flex items-center justify-center gap-[0.65cqw] rounded-[5px] leading-none no-underline transition-[background,transform] duration-[180ms] ease-out active:translate-y-px';

/** The two calls to action are identical in both branches except for their labels' colour. */
const cta = `${item} max-[901px]:static max-[901px]:order-2 max-[901px]:w-[min(100%,340px)] max-[901px]:min-h-12 max-[901px]:self-center max-[901px]:px-5 max-[901px]:py-3 max-[901px]:text-center max-[901px]:text-sm min-[901px]:text-[1.34cqw]`;

const mono = 'font-mono leading-[1.2] text-muted';

function Arrow() {
  return (
    <svg
      className="max-[901px]:h-[22px] max-[901px]:w-[22px] min-[901px]:h-[1.6cqw] min-[901px]:w-[1.6cqw]"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      aria-hidden="true"
    >
      <path d="M4 12h15M13 5l7 7-7 7" />
    </svg>
  );
}

/** Semantic translation of the founder-approved panoramic composition. */
export function HomeHero({ children }: { children?: ReactNode }) {
  return (
    <div className="@container relative bg-[var(--hero-ground-start)] [--hero-ground-end:#f4f0ea] [--hero-ground-start:#faf6f1] [--hero-support:#544761] dark:[--hero-ground-end:#1c1917] dark:[--hero-ground-start:#27221f] dark:[--hero-support:#d5c7e5]">
      <a className="heimdall-sr-only" href="#main">
        Skip to content
      </a>
      <header className="z-[4] border-b border-border max-[901px]:relative max-[901px]:flex max-[901px]:flex-wrap max-[901px]:items-center max-[901px]:gap-x-5 max-[901px]:gap-y-2 max-[901px]:p-5 min-[901px]:absolute min-[901px]:inset-x-0 min-[901px]:top-0 min-[901px]:block min-[901px]:h-[4.52cqw]">
        <Link
          className={`${mastItem} max-[901px]:mr-auto max-[901px]:text-[1.8rem] min-[901px]:left-[3.65%] min-[901px]:top-[1.19cqw] min-[901px]:text-[2.46cqw] font-display font-semibold tracking-[-0.035em]`}
          href="/"
        >
          Heimdall
        </Link>
        <nav
          className="max-[901px]:order-3 max-[901px]:flex max-[901px]:shrink max-[901px]:grow max-[901px]:basis-full max-[901px]:gap-6 max-[901px]:overflow-x-auto min-[901px]:contents"
          aria-label="Primary"
        >
          <Link className={`${navLink} min-[901px]:left-[36.48%]`} href="/product">
            Product
          </Link>
          <Link className={`${navLink} min-[901px]:left-[43.72%]`} href="/models">
            Models
          </Link>
          <Link className={`${navLink} min-[901px]:left-[50.5%]`} href="/docs">
            Docs
          </Link>
          <Link className={`${navLink} min-[901px]:left-[56.15%]`} href="/self-host">
            Self-host
          </Link>
        </nav>
        <Link className={`${navLink} min-[901px]:left-[79.2%]`} href="/workspaces">
          Sign in
        </Link>
        <Link
          className={`${button} max-[901px]:static max-[901px]:h-auto max-[901px]:min-h-11 max-[901px]:w-auto max-[901px]:px-4 max-[901px]:py-2.5 max-[901px]:text-[0.8125rem] min-[901px]:absolute min-[901px]:left-[84.92%] min-[901px]:top-[0.535cqw] min-[901px]:h-[3.32cqw] min-[901px]:w-[11.3%] min-[901px]:text-[1.34cqw] bg-accent text-on-accent hover:underline hover:underline-offset-[0.2em]`}
          href="/docs/getting-started"
        >
          Start building
        </Link>
      </header>
      <main id="main">
        <section
          className="@container relative w-full bg-[linear-gradient(180deg,var(--hero-ground-start),var(--hero-ground-end))] font-sans font-normal text-ink max-[901px]:flex max-[901px]:flex-col max-[901px]:aspect-auto max-[901px]:gap-6 max-[901px]:overflow-visible max-[901px]:px-5 max-[901px]:pt-14 min-[901px]:block min-[901px]:aspect-[1505/1045] min-[901px]:overflow-clip"
          aria-label="Heimdall model routing"
        >
          <ScrollSculpture
            className={`${item} plate-depth min-[901px]:left-(--r-routing-plate-x) min-[901px]:top-(--r-routing-plate-y) min-[901px]:h-(--r-routing-plate-h) min-[901px]:w-(--r-routing-plate-w) min-[901px]:object-fill max-[901px]:order-3 max-[901px]:my-4 max-[901px]:h-auto max-[901px]:w-full max-[901px]:object-contain`}
          />
          <div className="contents">
            <h1
              className={`${itemFilled} text-center text-inherit font-display font-semibold tracking-[-0.035em] min-[901px]:left-(--r-headline-x) min-[901px]:top-(--r-headline-y) min-[901px]:w-(--r-headline-w) min-[901px]:text-[7.4cqw] min-[901px]:leading-[0.91] min-[901px]:text-nowrap max-[901px]:order-0 max-[901px]:w-full max-[901px]:text-[clamp(3.2rem,10vw,5rem)] max-[901px]:leading-[1.05] max-[901px]:whitespace-normal`}
            >
              The right model
              <br />
              for the work.
            </h1>
            <p
              className={`${itemFilled} text-center text-[var(--hero-support)] tracking-[-0.035em] min-[901px]:left-(--r-intro-x) min-[901px]:top-(--r-intro-y) min-[901px]:w-(--r-intro-w) min-[901px]:text-[1.8cqw] min-[901px]:leading-[1.2] min-[901px]:whitespace-nowrap max-[901px]:order-1 max-[901px]:w-full max-[901px]:text-lg max-[901px]:leading-[1.7] max-[901px]:whitespace-normal`}
            >
              Set your rules. Heimdall picks the best value model and makes the call.
            </p>
            <Link
              className={`${cta} ${button} bg-accent text-on-accent hover:underline hover:underline-offset-[0.2em] min-[901px]:left-(--r-start-x) min-[901px]:top-(--r-start-y) min-[901px]:h-(--r-start-h) min-[901px]:w-(--r-start-w)`}
              href="/docs/getting-started"
            >
              Start building <Arrow />
            </Link>
            <Link
              className={`${cta} ${button} border border-muted bg-transparent text-ink hover:bg-surface-sunken min-[901px]:left-(--r-docs-x) min-[901px]:top-(--r-docs-y) min-[901px]:h-(--r-docs-h) min-[901px]:w-(--r-docs-w)`}
              href="/docs"
            >
              Explore the docs
            </Link>
            <span
              className={`${item} ${mono} min-[901px]:left-(--r-illustrative-label-x) min-[901px]:top-(--r-illustrative-label-y) min-[901px]:text-[0.95cqw] max-[901px]:order-4 max-[901px]:text-xs max-[901px]:text-center`}
            >
              Illustrative routing
            </span>
            <ol
              className="list-none min-[901px]:contents max-[901px]:mx-0 max-[901px]:mt-0 max-[901px]:mb-10 max-[901px]:flex max-[901px]:justify-between max-[901px]:order-5 max-[901px]:gap-3 max-[901px]:p-0"
              aria-label="Illustrative routing sequence"
            >
              <li
                className={`${item} ${mono} min-[901px]:left-(--r-requirements-x) min-[901px]:top-(--r-requirements-y) min-[901px]:text-[0.95cqw] max-[901px]:flex-1 max-[901px]:text-[0.7rem] max-[901px]:text-center`}
              >
                Your rules
              </li>
              <li
                className={`${item} ${mono} min-[901px]:left-(--r-models-label-x) min-[901px]:top-(--r-models-label-y) min-[901px]:text-[0.95cqw] max-[901px]:flex-1 max-[901px]:text-[0.7rem] max-[901px]:text-center`}
              >
                Models that fit
              </li>
              <li
                className={`${item} ${mono} min-[901px]:left-(--r-response-x) min-[901px]:top-(--r-response-y) min-[901px]:text-[0.95cqw] max-[901px]:flex-1 max-[901px]:text-[0.7rem] max-[901px]:text-center`}
              >
                Answer
              </li>
            </ol>
            <section
              className="min-[901px]:contents before:absolute before:inset-x-0 before:top-[83.83%] before:h-px before:bg-[#aaa5a0] max-[901px]:block max-[901px]:order-6 max-[901px]:border-t max-[901px]:border-border max-[901px]:pt-10 max-[901px]:before:hidden"
              aria-labelledby="control-heading"
            >
              <h2
                id="control-heading"
                className={`${itemFilled} text-left font-display font-semibold tracking-[-0.035em] min-[901px]:left-(--r-section-heading-x) min-[901px]:top-(--r-section-heading-y) min-[901px]:text-[4.4cqw] min-[901px]:leading-[1.1] max-[901px]:w-full max-[901px]:text-[2.4rem] max-[901px]:leading-[1.2]`}
              >
                Keep control. Route with intent.
              </h2>
              <p
                className={`${itemFilled} text-left text-[var(--hero-support)] tracking-[-0.035em] min-[901px]:left-(--r-section-intro-x) min-[901px]:top-(--r-section-intro-y) min-[901px]:text-[1.78cqw] min-[901px]:leading-[1.2] max-[901px]:mt-4 max-[901px]:w-full max-[901px]:text-base max-[901px]:leading-[1.7]`}
              >
                Choose the models and the limits. Your app keeps its history and runs its own tools.
              </p>
            </section>
          </div>
        </section>
        {children}
      </main>
    </div>
  );
}
