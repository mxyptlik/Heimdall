import type { ReactNode } from 'react';
import { SiteChrome } from './site-chrome';

/**
 * Auth surface shell (Tailwind migration W07).
 *
 * The two-column story/panel composition is preserved at its real breakpoints
 * (1000px and 760px), expressed as arbitrary media variants at the point of use
 * rather than as extra named theme stops, because each is used exactly here.
 * Colours come from the shared tokens, so light/dark needs no duplication.
 */
export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <SiteChrome surface="auth">
      <div className="grid grid-cols-[1fr_minmax(0,500px)] items-start gap-20 py-16 max-[1000px]:grid-cols-[1fr_1.2fr] max-[1000px]:gap-10 max-[760px]:grid-cols-[minmax(0,1fr)] max-[760px]:py-8">
        <aside className="sticky top-12 py-8">
          <h2 className="max-w-[12ch] font-display text-[clamp(3rem,4vw,4.5rem)] font-normal leading-[1.12]">
            One place to route the work.
          </h2>
          <p className="max-w-[44ch] text-muted">
            Your models, your provider credentials and your requirements. Bring them together in a
            workspace built for considered decisions.
          </p>
          <img
            src="/illustrations/redesign/routing-plate.png"
            width={2193}
            height={717}
            className="my-14 h-auto w-full"
            alt=""
            aria-hidden="true"
          />
          <p className="max-w-[44ch] text-muted">
            Model and tool selection. Your application keeps execution.
          </p>
        </aside>
        {/* Inside the layout the wrap's own padding, margin and centring are
            overridden to zero by the shell; only the max width survives. */}
        <div className="w-full max-w-[600px]">{children}</div>
      </div>
    </SiteChrome>
  );
}
