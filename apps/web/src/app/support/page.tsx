import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';

export const metadata = { title: 'Support', alternates: { canonical: '/support' } };

/**
 * Public support entry (FE066/FE067). This page does not create tickets: a
 * submission requires a verified session, so the honest public action is to sign
 * in. The recovery contact is a deployment configuration input and is therefore
 * shown as pending rather than invented — an email string never grants authority
 * and no address is published until the founder configures it.
 */
export default function SupportPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>Let’s get you unstuck.</h1>
        <p className="heimdall-lede">
          Support is available to signed-in customers. Raise a ticket from your workspace console
          and replies appear there; you can reopen a resolved ticket by replying to it.
        </p>
        <p>
          <Link href="/signin?returnTo=/console/support">Sign in to open a ticket</Link>
        </p>
      </section>
      <section className="heimdall-section">
        <h2>Find an answer first.</h2>
        <p>
          Check the troubleshooting guide for connection, policy, budget and streaming errors. For
          password accounts, start recovery from the sign-in page.
        </p>
        <div className="heimdall-actions">
          <Link
            className="heimdall-button heimdall-button--secondary"
            href="/docs/guides/troubleshooting"
          >
            Troubleshooting
          </Link>
          <Link href="/signin">Account recovery</Link>
        </div>
      </section>

      <section className="heimdall-section" aria-labelledby="locked-out">
        <h2 id="locked-out">If you cannot sign in</h2>
        <p>
          For email/password accounts, choose Forgot password on the sign-in page. Local development
          codes appear in gateway logs when log delivery is enabled. For Google accounts, recover
          access through Google. If neither works, contact the administrator of this deployment.
        </p>
        <div className="heimdall-notice" role="status">
          <strong>Pending configuration:</strong> the recovery contact is collected in the
          activation checklist. Nothing here is a working support address yet.
        </div>
      </section>

      <section className="heimdall-section" aria-labelledby="what-to-include">
        <h2 id="what-to-include">What to include</h2>
        <ul>
          <li>The request id from your activity list, if the problem was an inference call.</li>
          <li>What you expected and what happened instead.</li>
          <li>
            Never include an API key, provider key, password or other secret. A support reply is not
            a request for your credentials.
          </li>
        </ul>
      </section>
    </SiteChrome>
  );
}
