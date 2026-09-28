import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';

export const metadata = { title: 'Trust and data boundaries', alternates: { canonical: '/trust' } };

/**
 * Trust page (FE052). Everything stated here is a factual description of what
 * this build does and does not do. There is no certification, uptime promise or
 * compliance claim, because none has been established — inventing one would be a
 * false capability claim.
 */
export default function TrustPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>Trust and data boundaries</h1>
        <p className="heimdall-lede">
          What this software stores, what it does not, and where the limits are. This is a technical
          description of a pre-release build, not a certification.
        </p>
        <div className="heimdall-notice" role="status">
          No security certification, audit attestation or service-level commitment exists for this
          build. None is claimed.
        </div>
      </section>

      <section className="heimdall-section" aria-labelledby="stored">
        <h2 id="stored">What Heimdall stores</h2>
        <ul>
          <li>
            A stable <code>(issuer, subject)</code> link to your identity provider and the
            Heimdall-owned profile fields you enter.
          </li>
          <li>Workspace memberships, applications, policy versions and API-key metadata.</li>
          <li>
            For email/password accounts, salted password hashes and time-limited verification and
            recovery challenges. Google sign-in uses verified identity-provider tokens.
          </li>
          <li>
            Provider credentials encrypted on the server with connection wrapping material. They are
            not returned by the console API.
          </li>
          <li>
            Request <em>metadata</em> for activity: the decision, selected and actual model, timing,
            status and cost certainty. Request activity carries no prompt or completion content.
          </li>
          <li>Support tickets you submit, and the replies on them.</li>
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="not-stored">
        <h2 id="not-stored">What Heimdall does not store</h2>
        <ul>
          <li>
            Plaintext account passwords. Email/password credentials are verified against salted
            hashes. The local development delivery mode writes email codes to gateway logs;
            production email delivery must be configured separately.
          </li>
          <li>
            Provider keys in readable form. A customer connection secret is wrapped with
            authenticated encryption and is never returned by any API.
          </li>
          <li>API-key secrets. Only a hash is stored; the secret is shown once at issuance.</li>
          <li>
            Secrets in audit records — a redaction filter strips secret-bearing fields at write
            time.
          </li>
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="boundaries">
        <h2 id="boundaries">Deployment boundaries to know</h2>
        <ul>
          <li>
            <strong>BYOK is the default.</strong> Platform-funded inference is a separate mode that
            is off unless explicitly entitled, and there is no implicit fallback between them.
          </li>
          <li>
            <strong>The public site is static.</strong> Live inference requires a configured account
            authentication, provider credentials and a catalog; until those exist the console
            reports readiness as not ready rather than implying success.
          </li>
          <li>
            <strong>Billing is a demonstration.</strong> No payment gateway is used, no card or bank
            data is collected, and no price is published. Mock balances cannot touch a real budget.
          </li>
          <li>
            <strong>Retention is a read bound.</strong> A workspace can configure activity and audit
            retention windows; scheduled physical pruning is not claimed.
          </li>
          <li>
            <strong>Support notifications are suppressed until configured.</strong> Until a
            recipient and sender are set, tickets are recorded and no delivery is claimed.
          </li>
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="diagnostics">
        <h2 id="diagnostics">Diagnostics</h2>
        <p>
          A redacted diagnostic bundle is available from the console for support purposes. It is
          retrieved using your authenticated session and is never shared automatically: you decide
          whether to share it. It excludes secrets, session tokens, provider credentials and prompt
          content. See <Link href="/status">status</Link> for the current build state and{' '}
          <Link href="/support">support</Link> for how to reach us.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="legal">
        <h2 id="legal">Legal resources</h2>
        <p>
          The reviewed privacy notice and terms are final-activation inputs and do not exist yet.
          Until they are published, <Link href="/legal/privacy">privacy</Link> and{' '}
          <Link href="/legal/terms">terms</Link> state that plainly rather than presenting draft
          text as binding.
        </p>
      </section>
    </SiteChrome>
  );
}
