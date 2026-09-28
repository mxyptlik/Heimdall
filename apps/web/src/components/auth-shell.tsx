import type { ReactNode } from 'react';
import { SiteChrome } from './site-chrome';

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <SiteChrome surface="auth">
      <div className="heimdall-auth-layout">
        <aside className="heimdall-auth-story">
          <h2>One place to route the work.</h2>
          <p>
            Your models, your provider credentials and your requirements. Bring them together in a
            workspace built for considered decisions.
          </p>
          <img
            src="/illustrations/redesign/routing-plate.png"
            width={2193}
            height={717}
            style={{ maxWidth: '100%' }}
            alt=""
            aria-hidden="true"
          />
          <p>Model and tool selection. Your application keeps execution.</p>
        </aside>
        <div className="heimdall-auth-wrap">{children}</div>
      </div>
    </SiteChrome>
  );
}
